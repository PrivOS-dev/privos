"""Every refusal of privos-pkg has a code and an English text with named blanks. The command line translates the text through the
message catalog (branding/pkg/de.po): N_() only marks a text for xgettext, the program looks the text up again by its code."""
import unicodedata


def N_(text):
    return text


def safe_text(value, limit=160):
    """Text from a package, a repository or a user that is going to be shown: control characters (a terminal would obey them) and
    the invisible characters that turn text around are shown as \\u escapes, and it is cut off after `limit` characters."""
    s = value if isinstance(value, str) else str(value)
    out = []
    for ch in s:
        if unicodedata.category(ch)[0] == 'C' or ch == '\\':
            out.append('\\u%04x' % ord(ch) if ord(ch) <= 0xFFFF else '\\U%08x' % ord(ch))
        else:
            out.append(ch)
        if len(out) >= limit:
            out.append('...')
            break
    return ''.join(out)


MESSAGES = {
    # the package as a file
    'not-a-package': N_('This is not a PrivOS package file (%(why)s).'),
    'too-big': N_('The package is larger than this system accepts (%(why)s).'),
    'bad-manifest': N_('The package list inside the package is not valid: %(why)s'),
    'bad-signature-file': N_('The signature file of the package is not valid.'),
    'untrusted': N_('The package is not signed by a key you trust (key %(keyid)s). Add its public key with: privos-pkg key add FILE'),
    'bad-signature': N_('The signature does not match: the package was changed after it was signed, or it is signed with another key.'),
    'bad-data': N_('The files inside the package do not match its signed list: %(why)s'),
    'wrong-arch': N_('This package is for %(arch)s, this computer is %(mine)s.'),
    'unsafe-entry': N_('The package contains something that is refused: %(why)s'),
    # the state of the system
    'already-installed': N_('%(name)s %(version)s is installed already (use --reinstall to put it there again).'),
    'older-version': N_('%(name)s %(installed)s is installed; this package is the older %(version)s (use --allow-downgrade to go back).'),
    'not-installed': N_('%(name)s is not installed.'),
    'missing-dependency': N_('%(name)s needs %(need)s, which is not installed.'),
    'missing-lib': N_('%(name)s needs the library %(lib)s, which this system does not have.'),
    'needed-by': N_('%(name)s cannot be removed: %(others)s needs it.'),
    'breaks-dependent': N_('%(other)s needs %(need)s, so %(name)s %(version)s cannot go in.'),
    'conflict-package': N_('%(name)s cannot be installed together with %(other)s.'),
    'conflict-opt': N_('The folder %(path)s exists already and does not belong to a package. It was not touched.'),
    'conflict-link': N_('%(path)s exists already and was not made by a package. It was not touched.'),
    'conflict-link-pkg': N_('%(path)s belongs to the package %(owner)s already. It was not touched.'),
    'shadows-system': N_('%(path)s would hide the system program of the same name. Refused.'),
    'link-parent': N_('The folder %(folder)s is missing or is not a plain folder (a link?), so %(path)s cannot be made.'),
    'no-space': N_('Not enough free space: %(need)s needed, %(have)s free.'),
    'busy': N_('Another package operation is running. Try again in a minute.'),
    'bad-state': N_('The package database is damaged: %(why)s'),
    # trust
    'bad-key': N_('This is not a usable public key (%(why)s).'),
    'key-exists': N_('There is a key called %(name)s already.'),
    'no-key': N_('There is no key called %(name)s.'),
    'bad-name': N_('"%(name)s" is not a valid name.'),
    'insecure-trust': N_('The folder of the trusted keys is not safe (%(why)s). No package is accepted until that is fixed.'),
    # repositories
    'bad-repo': N_('The repository %(name)s cannot be used: %(why)s'),
    'repo-old': N_('The list of the repository %(name)s (number %(new)s) is not newer than the one you have (number %(old)s). Refused.'),
    'no-such-repo': N_('There is no repository called %(name)s.'),
    'repo-exists': N_('There is a repository called %(name)s already.'),
    'not-found': N_('No package called %(name)s was found. (privos-pkg repo update, privos-pkg search)'),
    'no-candidate': N_('%(name)s %(need)s is not available in any repository.'),
    'download': N_('The download failed: %(why)s'),
    'hash-mismatch': N_('The file does not match the checksum in the repository list.'),
    # the helper service
    'no-service': N_('The package helper does not answer (are you in the group pkgctl, and is privos-pkg.socket running?).'),
    'forbidden': N_('This account is not allowed to install software here (use su - as root).'),
    'bad-password': N_('Wrong password.'),
    'locked': N_('Too many wrong passwords. Wait a minute.'),
    'no-root-password': N_('Root has no password yet. Set one first (su -, then passwd): installing software needs it.'),
    'need-auth': N_('The root password is needed first.'),
    'bad-request': N_('Unreadable request.'),
    'internal': N_('Something went wrong inside the package helper (see the journal).'),
    'io': N_('A file operation failed: %(why)s'),
}


class PkgError(Exception):
    def __init__(self, code, **params):
        self.code = code
        self.params = {k: safe_text(v) if isinstance(v, str) else v for k, v in params.items()}
        super().__init__(self.english())

    def english(self):
        template = MESSAGES.get(self.code, self.code)
        try:
            return template % self.params
        except (KeyError, TypeError, ValueError):
            return template

    def to_dict(self):
        return {'ok': False, 'error': self.code, 'params': self.params}


def from_dict(d):
    """the error that a helper answered with (the other side of to_dict)"""
    params = d.get('params')
    return PkgError(d.get('error') if isinstance(d.get('error'), str) else 'internal', **(params if isinstance(params, dict) else {}))
