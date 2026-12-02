# Project Report: Secure Messenger and CipherBridge

## 1. Problem
Messengers usually protect messages on the wire. The weak spots are the places a message rests: the server's
database, the chat platform, a session token someone copied, and the person or device at the other end. We wanted to
show, with working code and repeatable attacks, what goes wrong in a naive messenger and what each defense stops.

The project has two clients on one server:
- **v1 (insecure target):** plaintext messages, no login, the server trusts every field it is sent. It is kept broken on purpose.
- **v2 (hardened):** end-to-end encryption in the browser, password accounts with sessions, keys kept on the device,
  a key-change warning, sensitive messages that expire. **CipherBridge** runs the same v2 client inside Telegram as a
  Mini App, and can seal a message into a `🔒SM2:` text that is safe to post in any chat (Telegram, WhatsApp).

## 2. Threat model (summary)
Full version with every adversary and the test that checks it: [THREAT_MODEL.md](THREAT_MODEL.md).

| Adversary | Defense in v2 |
| :--- | :--- |
| Someone in the middle (network or server) swapping keys | Signed keys, trust on first use, blocking key-change warning, safety numbers |
| Replay and tampering | Signed counters; ChaCha20-Poly1305 tag with the header as associated data; Ed25519 signature |
| Breached database | Only ciphertext, Argon2id password hashes, SHA-256 token hashes |
| Users without the right account; password guessing; stolen tokens | Session on every call, user from the token, ownership checks, 429 rate limit, logout and expiry |
| Script injection | Strict usernames, text only through `textContent` |
| Telegram reading chats; forged Telegram login | 🔒SM2 sealing on the phone; `initData` HMAC check with a 1-hour limit |
| Stolen device | Keys and history sealed with Argon2id + XChaCha20-Poly1305 under the password or PIN |

## 3. Design

### 3.1 Cryptography (libsodium only, no hand-made crypto)
Details and packet formats: [PROTOCOL.md](PROTOCOL.md).
- Each user has an **Ed25519** identity key (signing) and an **X25519** exchange key, made in the browser at sign-up.
  The public halves are signed and published; the private halves never leave the device.
- Two users get a shared secret with X25519. Each message key is derived from it and the message counter with
  `crypto_kdf_derive_from_key`, so every message has its own key (per-message keys, no Double Ratchet yet: stealing the shared secret exposes the
  whole conversation; see limits).
- Messages are encrypted with **ChaCha20-Poly1305** (random 12-byte nonce). The header (sender, recipient, counter,
  time, sensitive flags) is the associated data, and the sender signs header and ciphertext with Ed25519.
- The **safety number** is a BLAKE2b hash of both identity keys, shown as 6 groups of 4 digits.

### 3.2 Accounts and sessions (server)
- Passwords are hashed with **Argon2id** (PyNaCl). Unknown users and wrong passwords get the same answer, and a dummy
  hash keeps the timing the same.
- Login returns a random 32-byte token. The database stores only its **SHA-256 hash** and an expiry (24 h).
- Every v2 route takes the user from the token, never from the request body, and checks that the user owns what they touch.
- Login is limited to 5 tries per minute per IP and username (HTTP 429).

### 3.3 Keys on the device
The v2 client keeps a "vault" in browser storage: private keys, the identity key first seen for each contact,
counters and normal message history. It is sealed with **XChaCha20-Poly1305** under a key from **Argon2id** of the
password (in the Mini App: of a PIN of at least 6 characters). Sensitive messages are never saved.

### 3.4 Trust on first use
The first identity key seen for a contact is remembered. If the server later hands out a different key, the chat
turns red, sending is blocked and incoming messages are held until the user reviews the change and compares safety
numbers again.

### 3.5 Sensitive messages
A sensitive message carries a time limit (30 s to 5 min), can be view-once, and can ask for the password again before
opening. The client shows a countdown, wipes the message key with `sodium.memzero` and deletes the envelope from the
server. The server also deletes expired envelopes. A client-side **DLP** check (card numbers with the Luhn check,
Aadhaar-like numbers, API keys) switches sensitive mode on by itself.

### 3.6 CipherBridge (Telegram)
- **Login:** the Mini App sends Telegram's signed `initData` to `/api/tg/auth`. The server recomputes Telegram's
  HMAC-SHA256 with a key derived from the bot token, compares in constant time, and refuses data older than one hour.
  Each Telegram user gets the reserved name `tg_<id>`, which can't be registered or used with a password.
- **Sealing:** the message is encrypted on the phone exactly like a v2 message, with `channel: "telegram"` in the signed
  header, and written as `🔒SM2:` + base64url. Telegram, the bot and our server see only that text.
- **Opening:** paste the text, or forward it to the bot and tap **Decrypt**. The client checks the recipient, the key,
  the signature and tag, and then that this copy was not opened before.
- The bot never encrypts or decrypts: it has no keys. Typing a message to the bot would send it to Telegram as plain
  text, which is why sealing happens inside the Mini App.

## 4. Attacks and results
Fifteen attack modules in `attacks/` run each attack against v1 and v2 (`python attacks\run_all_attacks.py`).
Latest run (also in [RESULTS.md](RESULTS.md)): **16/16 PASS**. Attacks 11–15 belong to the workspace extension (section 7).

| Attack | v1 result | v2 result |
| :--- | :--- | :--- |
| MITM swaps keys | succeeds silently | key change detected |
| Replay captured message | accepted twice | rejected |
| Tamper with ciphertext | altered text shown | auth tag fails |
| Dump server database | plaintext readable | only ciphertext |
| Open expired message | still readable | key gone, undecryptable |
| Unauthorized access | all succeed | blocked (401/403/404/429) |
| Forged Telegram login | any name accepted | forged login rejected |
| Telegram reads the chat | Telegram reads it | only ciphertext, tamper caught |
| Reuse old/stolen session | no session needed | old/stolen token refused |
| Script injection (XSS) | script runs | shown as text |
| Removed member reads channel | outsider reads it | locked out (404) |
| Server adds fake member | fake member reads it | fake member refused |
| Steal stored files | plaintext readable | only ciphertext, tamper caught |
| Trace a leaked copy | can't tell who leaked | leaker identified |
| Server learns metadata | exact size and time | sizes padded, rough times |

How we know the tests are real:
- Each test must see v1 fail *and* v2 hold; a test that only checks v2 could pass for the wrong reason.
- We weakened the code on purpose and checked that the matching test turns red: removing the `initData` age check or the
  hash check, and adding an `innerHTML` line to the v2 code.
- The Telegram tests sign with a bot token made up inside the test, never the real one.
- Browser checks (Playwright) covered both clients: sign-up, chatting both ways, verification, reload keeping history,
  sensitive reveal and burn, key change blocking sending, the Mini App PIN flow, sealing and opening, phone widths.
- CipherBridge was also tried on a real phone: sealed in the Mini App, sent through WhatsApp, opened in the web app.

## 5. Limitations
Full list: [THREAT_MODEL.md, section 5](THREAT_MODEL.md#5-known-limits-honest-boundary).
1. **Per-message keys, no Double Ratchet yet:** message keys come from one long-term shared secret. Saved ciphertext
   plus a later-stolen private key reveals those messages.
2. **Trust in served code:** the web app and Mini App are JavaScript from our server; a compromised server could change it.
3. **Recipients can keep a copy:** expiry and view-once are enforced by the recipient's app; screenshots always work.
4. **Metadata:** the server and Telegram see who talks to whom and roughly when. Since step 11.4 sizes are padded
   and times rounded (section 7), which reduces this but doesn't remove it.
5. **Demo setup:** plain http on the laptop, a Cloudflare quick tunnel for the phone, rate limits in memory.
6. **XSS check** is a code scan plus server checks, not an attack run in a real browser.
7. **One device per account:** keys live in one browser; another browser means new keys and a key-change warning.

## 6. Future work
1. **Double Ratchet** (as in Signal), so a key stolen today doesn't open old messages, and the chat recovers after a key leak.
2. **Smoother Telegram flow:** a one-tap **Open** button under every sealed message, and sealing straight back into the
   chat it was started from.
3. **Seal in any app:** an Android keyboard or a browser extension (WhatsApp Web, Telegram Web) that encrypts before the
   app sees the text.
4. **Public deployment:** an always-on host with HTTPS end to end, a database with backups, the bot in webhook mode,
   v1 and lab endpoints switched off, and a Content-Security-Policy header.
5. **Multi-device:** move keys to a second device safely (for example with a QR code).
6. **Post-quantum key agreement** (hybrid X25519 + ML-KEM-768) and **sealed sender** to hide who sent a message from
   the server (see 7.6 for why it was skipped in step 11).
7. **Workspace key rotation** when a member is removed, and separate keys for each direction of a pair (section 7.5).

## 7. Extension: Campus Secure Workspace (step 11)

### 7.1 Problem
After the first review the question was: "How would this actually be useful?" In colleges, exam papers, internal marks
and student data move through personal WhatsApp groups and shared drives. Leaks happen, the college has no control,
and team-chat providers such as Slack or Google Chat can read everything by default. An exam cell needs a team chat
where the server can't read the papers, a removed person loses access, and a leak can be traced.

### 7.2 Solution
- **Workspaces and channels.** The admin (for example the exam cell) creates a workspace and shares an invite code
  `code.tag`. The tag is a hash of the admin's identity key, so a new member's app can check the admin's key without
  trusting the server. The admin approves each person; the app then hands them the workspace key in a sealed box
  (`crypto_box_seal`). Workspace and channel names are encrypted with that key.
- **Signed member lists.** Every member list is signed by the admin's Ed25519 key and carries a version number. Apps
  refuse a list with a bad signature, an older version (rollback), or a different list with the same version (fork),
  and they check that each member's public keys match the signed list.
- **Fan-out.** A channel message is encrypted separately for each member with the existing pairwise keys (a separate
  KDF context, `GrpKey__`, so channel keys never equal 1:1 keys). The server stores channel messages without a sender
  and with the time rounded to the hour. Removed members are locked out by the server and get nothing new from the apps.
- **Encrypted files.** A file is encrypted on the device with XChaCha20-Poly1305 and its own random key; only the
  ciphertext is uploaded (to local disk, or to an S3 bucket: Floci, a local AWS emulator in Docker, now; real AWS
  later by changing the endpoint). The file key and a BLAKE2b hash of the stored blob travel inside each member's
  encrypted message.
- **Leak tracing.** Images open on a canvas with the viewer's name stamped across them (click to zoom). Every channel
  text carries an invisible per-member mark (zero-width characters encoding a tag keyed with the workspace key);
  "Check a leaked text" says whose copy it was, as evidence, not proof.
- **Less metadata.** Texts are padded to 256-byte blocks and files to 64 KB blocks (the padding flag is in the signed
  header); v2 times are stored rounded down to the hour; the server keeps no access log with IP addresses.
- **Installable app.** `/v2/` has a manifest and a service worker, so it can be installed on a laptop or phone. The
  service worker only shows an offline page and never caches code, API answers or keys.

### 7.3 Security testing
Each test runs the same attack against v1 and v2 and passes only if v1 breaks and v2 holds.
| # | Attack (file) | What the attacker tries |
| :- | :--- | :--- |
| 11 | `test_channel_removed_member.py` | A removed member (and an outsider) reads waiting and new messages, the member list and files, posts, and rejoins with an old or new invite code. |
| 12 | `test_roster_forgery.py` | The server adds Mallory to the signed list, replaces the list with one Mallory signed, swaps Cat's keys for Mallory's, serves an old list that still had Mallory, and names Mallory as admin to a new member. |
| 13 | `test_file_storage.py` | A thief reads a stored file (disk or S3 bucket), changes one byte, and swaps it for another file. |
| 14 | `test_leak_trace.py` | A member forwards a channel text, hoping every copy looks the same. |
| 15 | `test_metadata.py` | With the database and storage, the server tries to learn text lengths, file sizes, exact send times and IP addresses. |

We also checked that the tests can fail: attack 12 fails if the member-list signature check is removed, and attack 15
fails 6 checks on the code from before padding. Attack 13 passed with both storage types (local disk and Floci S3).
Browser tests (Playwright, three users) cover create, invite, approve, remove, channel messages, images, downloads and the leak check.

### 7.4 Results
From [RESULTS.md](RESULTS.md) (all PASS):
| Attack | v1 result | v2 result |
| :--- | :--- | :--- |
| Removed member reads channel | outsider reads it | locked out (404) |
| Server adds fake member | fake member reads it | fake member refused |
| Steal stored files | plaintext readable | only ciphertext, tamper caught |
| Trace a leaked copy | can't tell who leaked | leaker identified |
| Server learns metadata | exact size and time | sizes padded, rough times |

### 7.5 Limitations
Full list: [THREAT_MODEL.md, section 5](THREAT_MODEL.md#5-known-limits-honest-boundary), limits 4 and 10–15.
1. The workspace key isn't changed when a member is removed: they keep that key and the names they already saw.
2. The server can freeze or withhold member lists and messages (it can't forge a list), and sees who is in which channel.
3. Keys for a pair of users are the same in both directions (random nonces keep this safe).
4. Padding hides the exact size, not the size bucket. Timer messages keep an exact delete time (`expires_at`), which
   reveals when they were sent. The server still sees IP addresses while handling requests.
5. Leak tracing is evidence, not proof: every member holds the mark key, retyping removes the mark, and only images
   get a visible stamp.
6. Installing the app doesn't remove the need to trust the code our server sends.

### 7.6 Future work for workspaces
1. **Group key rotation on removal**, with a rename route so names can be re-encrypted under the new key.
2. **Sealed sender.** Planned as step 11.5 and skipped on purpose: it needs a send route without a login (against our
   rule that the sender always comes from the session), and the server would still see the logged-in browser, the IP
   address and the time, so it would hide little.
3. Per-direction keys, **Double Ratchet** and a **post-quantum hybrid** (X25519 + ML-KEM-768) for channels too.
4. Real AWS S3 at the public launch (only the endpoint and credentials change), and a delete route that also removes stored files.
