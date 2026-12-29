/* privos-tpm - the chip of this computer (TPM 2.0) as a key of the encrypted disk, together with a passphrase (docs/INSTALL.md, "The chip")
 *
 *   privos-tpm state          one line about the chip: NAME ready|locked|blind, or: none
 *   privos-tpm make           stdin: the passphrase (all bytes) -> a line "BLOB SECRET" (base64, hex): the secret is new, and the blob is all that is needed to get it back
 *   privos-tpm check BLOB     would the chip open it now? Nothing is tried, the answer is in the exit code
 *   privos-tpm open BLOB      stdin: the passphrase -> the 64 bytes of the secret
 *
 * exit code: 0 yes, 1 something went wrong (stderr says what), 2 there is no such chip, 3 the computer does not start the way it did then (Secure Boot, its keys),
 *            4 that is not the passphrase, 5 the chip takes no passphrase for a while, 6 it is another chip, or it was cleared, 7 it knows nothing about the start
 *
 * The secret is sealed inside of the chip. It comes out when two things are right: register 7, in which the UEFI writes down at every start whether Secure Boot is on and with
 * whose keys, and the passphrase. The chip counts wrong ones and stops answering for a while when there are too many: that is what a disk alone cannot do. It never gets
 * the passphrase itself, only what a slow function (scrypt) makes of it, and what goes over the wires to a chip that sits on the board is encrypted.
 * The disk is opened by the secret with the passphrase behind it: whoever gets the secret out of a bad chip still has to guess that one. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <tss2/tss2_esys.h>
#include <tss2/tss2_mu.h>
#include <tss2/tss2_rc.h>
#ifdef TEST_CHIP
#include <tss2/tss2_tctildr.h>
#else
#include <tss2/tss2_tcti_device.h>
#endif
#include <unistd.h>

enum { YES, TROUBLE, NONE, CHANGED, WRONG, LOCKED, OTHER, BLIND };
enum { SECRET = 64, SALT = 16, AUTH = 32, TYPED = 1024, VERSION = 1 };
#define DEVICE "/dev/tpmrm0"
#define SRK 0x81000001u                 /* where the key of a chip lies that somebody (Windows) has set up already */

static ESYS_CONTEXT *e;
static ESYS_TR parent = ESYS_TR_NONE, session = ESYS_TR_NONE, object = ESYS_TR_NONE;
static TPM2_HANDLE parent_at;           /* 0: made anew each time, always the same one; else: the place in the chip */
static TPM2B_NAME *parent_name;
static const TPMT_SYM_DEF aes = { .algorithm = TPM2_ALG_AES, .keyBits.aes = 128, .mode.aes = TPM2_ALG_CFB };
static const TPML_PCR_SELECTION seven = { .count = 1, .pcrSelections = { { .hash = TPM2_ALG_SHA256, .sizeofSelect = 3, .pcrSelect = { 0x80, 0, 0 } } } };

static uint8_t typed[TYPED + 1], auth_bytes[AUTH];
static size_t len;

static int fail(int code, const char *what, TSS2_RC rc)
{
    if (rc) fprintf(stderr, "privos-tpm: %s: %s\n", what, Tss2_RC_Decode(rc));
    else fprintf(stderr, "privos-tpm: %s\n", what);
    return code;
}

/* what an answer of the chip means; anything else is TROUBLE */
static int meaning(TSS2_RC rc)
{
    if (rc & 0xffff0000u) return TROUBLE;                       /* (said by the library, not by the chip) */
    if ((rc & 0xfff) == TPM2_RC_LOCKOUT) return LOCKED;
    if (!(rc & TPM2_RC_FMT1)) return TROUBLE;
    switch (rc & (TPM2_RC_FMT1 | 0x3f)) {
    case TPM2_RC_AUTH_FAIL: case TPM2_RC_BAD_AUTH: return WRONG;
    case TPM2_RC_POLICY_FAIL: return CHANGED;
    case TPM2_RC_INTEGRITY: return OTHER;
    }
    return TROUBLE;
}

static int find_chip(void)
{
    TSS2_TCTI_CONTEXT *way = NULL;
    TSS2_RC rc;
#ifdef TEST_CHIP
    const char *where = getenv("PRIVOS_CHIP");                  /* (tests: a chip made of software) */
    if (!where || !*where) return NONE;
    if ((rc = Tss2_TctiLdr_Initialize(where, &way))) return fail(NONE, where, rc);
#else
    size_t n = 0;
    if (access(DEVICE, F_OK)) return NONE;
    if ((rc = Tss2_Tcti_Device_Init(NULL, &n, NULL)) || !(way = calloc(1, n)) || (rc = Tss2_Tcti_Device_Init(way, &n, DEVICE))) return fail(TROUBLE, DEVICE, rc);
#endif
    if ((rc = Esys_Initialize(&e, way, NULL))) return fail(TROUBLE, "the chip does not answer", rc);
    return YES;
}

static uint32_t property(uint32_t which)
{
    TPMS_CAPABILITY_DATA *c = NULL;
    uint32_t v = 0;
    if (!Esys_GetCapability(e, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, TPM2_CAP_TPM_PROPERTIES, which, 1, NULL, &c) && c->data.tpmProperties.count &&
        c->data.tpmProperties.tpmProperty[0].property == which)
        v = c->data.tpmProperties.tpmProperty[0].value;
    Esys_Free(c);
    return v;
}

/* does the UEFI write into register 7 (in the form that is used here)? */
static int measured(void)
{
    TPML_PCR_SELECTION *got = NULL;
    TPML_DIGEST *v = NULL;
    uint32_t n;
    int ok = 0;
    if (!Esys_PCR_Read(e, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, &seven, &n, &got, &v) && v->count == 1 && v->digests[0].size == TPM2_SHA256_DIGEST_SIZE)
        for (int i = 0; i < TPM2_SHA256_DIGEST_SIZE; ++i) ok |= v->digests[0].buffer[i] != 0 && v->digests[0].buffer[i] != 0xff;
    Esys_Free(got);
    Esys_Free(v);
    return ok;
}

/* the key under which the secret lies: the chip makes the same one again as long as nobody clears it. If its owner has a password, the one that is there already */
static int find_parent(TPM2_HANDLE want, int any)
{
    static const TPM2B_PUBLIC key = { .publicArea = {
        .type = TPM2_ALG_ECC, .nameAlg = TPM2_ALG_SHA256,
        .objectAttributes = TPMA_OBJECT_RESTRICTED | TPMA_OBJECT_DECRYPT | TPMA_OBJECT_FIXEDTPM | TPMA_OBJECT_FIXEDPARENT | TPMA_OBJECT_SENSITIVEDATAORIGIN | TPMA_OBJECT_USERWITHAUTH | TPMA_OBJECT_NODA,
        .parameters.eccDetail = { .symmetric = { .algorithm = TPM2_ALG_AES, .keyBits.aes = 128, .mode.aes = TPM2_ALG_CFB }, .scheme.scheme = TPM2_ALG_NULL, .curveID = TPM2_ECC_NIST_P256, .kdf.scheme = TPM2_ALG_NULL },
        .unique.ecc = { .x.size = 32, .y.size = 32 } } };
    static const TPM2B_SENSITIVE_CREATE nothing;
    static const TPM2B_DATA outside;
    static const TPML_PCR_SELECTION none;
    TSS2_RC rc = 1;
    if (any || !want) {
        TPM2B_PUBLIC *pub = NULL;
        TPM2B_CREATION_DATA *data = NULL;
        TPM2B_DIGEST *hash = NULL;
        TPMT_TK_CREATION *ticket = NULL;
        rc = Esys_CreatePrimary(e, ESYS_TR_RH_OWNER, ESYS_TR_PASSWORD, ESYS_TR_NONE, ESYS_TR_NONE, &nothing, &key, &outside, &none, &parent, &pub, &data, &hash, &ticket);
        Esys_Free(pub); Esys_Free(data); Esys_Free(hash); Esys_Free(ticket);
        parent_at = 0;
    }
    if (rc && (any || want)) {
        TSS2_RC again = Esys_TR_FromTPMPublic(e, any ? SRK : want, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, &parent);
        if (!any || !again) rc = again;
        parent_at = any ? SRK : want;
    }
    if (rc) return fail(want ? OTHER : TROUBLE, "the chip gives no key", rc);
    if ((rc = Esys_TR_GetName(e, parent, &parent_name))) return fail(TROUBLE, "the key of the chip has no name", rc);
    return YES;
}

/* a session that hides what is said in it from whoever listens on the wires */
static int begin(TPM2_SE kind)
{
    if (session != ESYS_TR_NONE) Esys_FlushContext(e, session);
    session = ESYS_TR_NONE;
    TSS2_RC rc = Esys_StartAuthSession(e, parent, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, NULL, kind, &aes, TPM2_ALG_SHA256, &session);
    if (!rc) rc = Esys_TRSess_SetAttributes(e, session, TPMA_SESSION_CONTINUESESSION | TPMA_SESSION_ENCRYPT | (kind == TPM2_SE_HMAC ? TPMA_SESSION_DECRYPT : 0), 0xff);
    return rc ? fail(TROUBLE, "the chip starts no session", rc) : YES;
}

/* the condition: register 7 as it is now, and the passphrase -> its digest */
static int policy(TPM2B_DIGEST **out)
{
    static const TPM2B_DIGEST as_it_is;
    TSS2_RC rc = Esys_PolicyPCR(e, session, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, &as_it_is, &seven);
    if (!rc) rc = Esys_PolicyAuthValue(e, session, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE);
    if (!rc && out) rc = Esys_PolicyGetDigest(e, session, ESYS_TR_NONE, ESYS_TR_NONE, ESYS_TR_NONE, out);
    return rc ? fail(TROUBLE, "the chip knows no such condition", rc) : YES;
}

static int read_typed(void)
{
    ssize_t n;
    while (len < sizeof typed && (n = read(0, typed + len, sizeof typed - len)) > 0) len += (size_t)n;
    return len && len <= TYPED ? YES : fail(TROUBLE, "a passphrase of 1 to 1024 bytes is needed", 0);
}

static int stretch(const uint8_t *salt)
{
    return EVP_PBE_scrypt((const char *)typed, len, salt, SALT, 1 << 17, 8, 1, 256ull << 20, auth_bytes, AUTH) == 1 ? YES : fail(TROUBLE, "no scrypt", 0);
}

/* ---------------------------------------------------------------------------------------------- the blob: version, place of the parent, salt, name of the parent, public, private */
static struct { TPM2_HANDLE at; uint8_t salt[SALT]; TPM2B_NAME name; TPM2B_PUBLIC pub; TPM2B_PRIVATE priv; } blob;

static int read_blob(const char *text)
{
    uint8_t raw[4096];
    size_t n = strlen(text), at = 0;
    if (!n || n % 4 || n / 4 * 3 > sizeof raw) return fail(TROUBLE, "this is no blob", 0);
    int got = EVP_DecodeBlock(raw, (const unsigned char *)text, (int)n);
    if (got < 1 + 4 + SALT || raw[0] != VERSION) return fail(TROUBLE, "this is no blob", 0);
    n = (size_t)got;
    blob.at = (TPM2_HANDLE)raw[1] << 24 | (TPM2_HANDLE)raw[2] << 16 | (TPM2_HANDLE)raw[3] << 8 | raw[4];
    memcpy(blob.salt, raw + 5, SALT);
    at = 5 + SALT;
    if (Tss2_MU_TPM2B_NAME_Unmarshal(raw, n, &at, &blob.name) || Tss2_MU_TPM2B_PUBLIC_Unmarshal(raw, n, &at, &blob.pub) || Tss2_MU_TPM2B_PRIVATE_Unmarshal(raw, n, &at, &blob.priv))
        return fail(TROUBLE, "the blob is damaged", 0);
    return YES;
}

static int write_blob(char *out, size_t room)
{
    uint8_t raw[4096] = { VERSION, (uint8_t)(blob.at >> 24), (uint8_t)(blob.at >> 16), (uint8_t)(blob.at >> 8), (uint8_t)blob.at };
    size_t at = 5 + SALT;
    memcpy(raw + 5, blob.salt, SALT);
    if (Tss2_MU_TPM2B_NAME_Marshal(&blob.name, raw, sizeof raw, &at) || Tss2_MU_TPM2B_PUBLIC_Marshal(&blob.pub, raw, sizeof raw, &at) || Tss2_MU_TPM2B_PRIVATE_Marshal(&blob.priv, raw, sizeof raw, &at) ||
        (at + 2) / 3 * 4 + 1 > room)
        return fail(TROUBLE, "the blob has no room", 0);
    EVP_EncodeBlock((unsigned char *)out, raw, (int)at);
    return YES;
}

/* ---------------------------------------------------------------------------------------------- what can be asked */
static int state(void)
{
    char name[5] = "";
    int r = find_chip();
    if (r) { puts("none"); return r; }
    uint32_t m = property(TPM2_PT_MANUFACTURER);
    for (int i = 0, n = 0; i < 4; ++i) {
        char c = (char)(m >> (24 - 8 * i));
        if ((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')) name[n++] = c;
    }
    r = !measured() ? BLIND : property(TPM2_PT_PERMANENT) & TPMA_PERMANENT_INLOCKOUT ? LOCKED : YES;
    printf("%s %s\n", *name ? name : "TPM", r == BLIND ? "blind" : r == LOCKED ? "locked" : "ready");
    return r;
}

static int make(void)
{
    uint8_t secret[SECRET];
    char text[8192];
    TPM2B_DIGEST *want = NULL;
    TPM2B_PUBLIC *pub = NULL;
    TPM2B_PRIVATE *priv = NULL;
    TPM2B_CREATION_DATA *data = NULL;
    TPM2B_DIGEST *hash = NULL;
    TPMT_TK_CREATION *ticket = NULL;
    static const TPM2B_DATA outside;
    static const TPML_PCR_SELECTION none;
    int r = read_typed();
    if (r || (r = find_chip())) return r;
    if (!measured()) return fail(BLIND, "the UEFI writes nothing into register 7 of the chip", 0);
    if (RAND_bytes(secret, SECRET) != 1 || RAND_bytes(blob.salt, SALT) != 1) return fail(TROUBLE, "no random numbers", 0);
    if ((r = stretch(blob.salt)) || (r = find_parent(0, 1)) || (r = begin(TPM2_SE_TRIAL)) || (r = policy(&want)) || (r = begin(TPM2_SE_HMAC))) return r;

    TPM2B_SENSITIVE_CREATE in = { .sensitive = { .userAuth.size = AUTH, .data.size = SECRET } };
    memcpy(in.sensitive.userAuth.buffer, auth_bytes, AUTH);
    memcpy(in.sensitive.data.buffer, secret, SECRET);
    /* (no NODA: wrong passphrases count. No USERWITHAUTH: only the condition opens it) */
    TPM2B_PUBLIC what = { .publicArea = { .type = TPM2_ALG_KEYEDHASH, .nameAlg = TPM2_ALG_SHA256, .objectAttributes = TPMA_OBJECT_FIXEDTPM | TPMA_OBJECT_FIXEDPARENT, .authPolicy = *want,
                                          .parameters.keyedHashDetail.scheme.scheme = TPM2_ALG_NULL } };
    TSS2_RC rc = Esys_Create(e, parent, session, ESYS_TR_NONE, ESYS_TR_NONE, &in, &what, &outside, &none, &priv, &pub, &data, &hash, &ticket);
    explicit_bzero(&in, sizeof in);
    if (rc) return fail(TROUBLE, "the chip does not keep the secret", rc);
    blob.at = parent_at;
    blob.name = *parent_name;
    blob.pub = *pub;
    blob.priv = *priv;
    if ((r = write_blob(text, sizeof text))) return r;
    printf("%s ", text);
    for (int i = 0; i < SECRET; ++i) printf("%02x", secret[i]);
    puts("");
    explicit_bzero(secret, sizeof secret);
    return YES;
}

/* loads what is sealed -> YES, or what is in the way */
static int load(const char *text)
{
    TPM2B_DIGEST *now = NULL;
    int r = read_blob(text);
    if (r || (r = find_chip()) || (r = find_parent(blob.at, 0))) return r;
    if (parent_name->size != blob.name.size || memcmp(parent_name->name, blob.name.name, blob.name.size)) return OTHER;
    if ((r = begin(TPM2_SE_HMAC))) return r;
    TSS2_RC rc = Esys_Load(e, parent, session, ESYS_TR_NONE, ESYS_TR_NONE, &blob.priv, &blob.pub, &object);
    if (rc) return meaning(rc) == OTHER ? OTHER : fail(TROUBLE, "the chip does not take the blob", rc);
    if ((r = begin(TPM2_SE_POLICY)) || (r = policy(&now))) return r;
    if (now->size != blob.pub.publicArea.authPolicy.size || memcmp(now->buffer, blob.pub.publicArea.authPolicy.buffer, now->size)) return CHANGED;
    return property(TPM2_PT_PERMANENT) & TPMA_PERMANENT_INLOCKOUT ? LOCKED : YES;
}

static int open_it(const char *text)
{
    TPM2B_AUTH auth = { .size = AUTH };
    TPM2B_SENSITIVE_DATA *data = NULL;
    int r = read_typed();
    if (r || (r = load(text)) || (r = stretch(blob.salt))) return r;
    memcpy(auth.buffer, auth_bytes, AUTH);
    TSS2_RC rc = Esys_TR_SetAuth(e, object, &auth);
    if (!rc) rc = Esys_Unseal(e, object, session, ESYS_TR_NONE, ESYS_TR_NONE, &data);
    explicit_bzero(&auth, sizeof auth);
    if (rc) return (r = meaning(rc)) == TROUBLE ? fail(TROUBLE, "the chip does not open it", rc) : r;
    if (data->size != SECRET || write(1, data->buffer, SECRET) != SECRET) r = fail(TROUBLE, "the secret has the wrong size", 0);
    explicit_bzero(data, sizeof *data);
    Esys_Free(data);
    return r;
}

int main(int argc, char **argv)
{
    int r = 64;
    (void)!mlock(typed, sizeof typed);
    (void)!mlock(auth_bytes, sizeof auth_bytes);
    setenv("TSS2_LOG", "all+NONE", 0);                          /* (the library would explain every wrong passphrase at length) */
    if (argc == 2 && !strcmp(argv[1], "state")) r = state();
    else if (argc == 2 && !strcmp(argv[1], "make")) r = make();
    else if (argc == 3 && !strcmp(argv[1], "check")) r = load(argv[2]);
    else if (argc == 3 && !strcmp(argv[1], "open")) r = open_it(argv[2]);
    else fputs("usage: privos-tpm state | make | check BLOB | open BLOB\n", stderr);
    explicit_bzero(typed, sizeof typed);
    explicit_bzero(auth_bytes, sizeof auth_bytes);
    if (e) {
        if (session != ESYS_TR_NONE) Esys_FlushContext(e, session);        /* (the kernel would do this when the device is closed) */
        if (object != ESYS_TR_NONE) Esys_FlushContext(e, object);
        if (parent != ESYS_TR_NONE && !parent_at) Esys_FlushContext(e, parent);
        Esys_Finalize(&e);
    }
    return fflush(stdout) || ferror(stdout) ? TROUBLE : r;
}
