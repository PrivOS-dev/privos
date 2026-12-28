// PrivOS: switches on the browser's AutoConfig file privos.cfg (next to the zen program, root-owned like this file).
// AutoConfig runs after all other preference files, so its values win; the policy engine (distribution/policies.json)
// can only set a fixed list of preference prefixes, this file does the rest.
pref("general.config.filename", "privos.cfg");
pref("general.config.obscure_value", 0);
