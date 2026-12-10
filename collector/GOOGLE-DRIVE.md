# Upload of the archives to Google Drive

This setup is done once. It turns on the upload of the archives that the backup of production makes.
[OPERATIONS.md](OPERATIONS.md) describes the backup ("Backup") and what the upload does at each backup ("The upload to Google Drive").

## Purpose

The archives of `backups/` are on the same disk as the data that they copy.
A copy on Google Drive survives the loss of the disk or of the server.

## Approach

The backup uploads with [rclone](https://rclone.org/drive/), under your Google account. rclone needs 2 things from you:

- **Your own client ID**: the identity under which rclone talks to Google. rclone has a shared one, but
  "This shared client_id is being retired and will stop working during 2026"
  ([rclone documentation](https://rclone.org/drive/#making-your-own-client-id)).
- **The scope `drive.file`**: with it, rclone gets "Access to files created by rclone only"
  ([rclone documentation](https://rclone.org/drive/#scopes)). It does not see the rest of your Google Drive.

rclone writes the result of the sign-in into the file `secrets/rclone.conf`. The backup container reads this file when it starts.
While the file is empty, the backup does not upload. Every archive holds a copy of the file.

## Setup

Type the commands of the server in `collector/`.

**Step 1: create the client ID.** Follow <https://rclone.org/drive/#making-your-own-client-id>, in a browser:
in the Google API Console, you create a project, enable the "Google Drive API", configure the consent screen
and create an OAuth client. At the end Google shows 2 values, a client ID and a client secret: step 2 asks for them.
2 points of that page matter here: the application type is "Desktop app", and you click "PUBLISH APP".
With an application left in "Testing", "any grants will expire after a week".

**Step 2: sign in.** rclone runs on the server, and the sign-in page of Google opens in a browser, on your PC.
During the sign-in, rclone waits on port 53682 of the server. An SSH session carries this port to the PC
([rclone documentation, "Configuring using SSH Tunnel"](https://rclone.org/remote_setup/)).

```bash
# On the PC: open an SSH session to the server that carries port 53682. Keep it open during the sign-in.
# <user> stands for the name of your user on the server
ssh -L localhost:53682:localhost:53682 <user>@192.168.1.66
# On the server, in collector/: start the configuration of rclone. It writes secrets/rclone.conf
docker run --rm -it --user "$(id -u):$(id -g)" --network host -v "$PWD/secrets:/cfg" \
    rclone/rclone:1.76.0 config --config /cfg/rclone.conf
```

The answers, in the order of the questions of rclone:

1. `n`, for a new remote. Name: `gdrive`. The backup script looks for this exact name.
2. Storage: `drive`.
3. client_id and client_secret: the 2 values of step 1.
4. scope: `drive.file`.
5. service_account_file, then "Edit advanced config?": press Enter.
6. "Use web browser to automatically authenticate rclone with remote?": `y`.
   rclone prints `Failed to open browser automatically`, because the server has no browser,
   then a link `http://127.0.0.1:53682/auth?state=...`. Open this link in the browser of the PC and sign in to Google.
7. "Configure this as a Shared Drive (Team Drive)?": `n`. "Keep this "gdrive" remote?": `y`. Then `q` to quit.

**Step 3: restart the backup container.**

```bash
# Restart the backup container. It reads the new rclone.conf and makes 1 backup
docker compose restart backup
# Show the log of the backup. Type this command again until its last line is
# "Google Drive: gdrive:garden-reporter-backups is up to date", or a line with "ERROR"
docker compose logs --since 10m backup
```

This first upload copies every archive of `backups/`, 4.4 MB each on 2026-12-08: it takes longer than the next ones.
rclone creates the folder `garden-reporter-backups` itself.
With the scope `drive.file`, it does not see a folder that you create by hand in Google Drive.
With a line `ERROR`, the lines of rclone above it name the cause.

## Sign in again

When the sign-in is expired or revoked, the upload fails: the log of the backup shows the error lines of rclone,
then `ERROR: upload to Google Drive failed; the archive stays on the server`.
The command `config reconnect` of rclone signs in again for an existing remote
([rclone documentation](https://rclone.org/commands/rclone_config_reconnect/)).

```bash
# On the PC: the same SSH session as in step 2. Keep it open during the sign-in
ssh -L localhost:53682:localhost:53682 <user>@192.168.1.66
# On the server, in collector/: sign in again for the remote "gdrive". It writes secrets/rclone.conf again
docker run --rm -it --user "$(id -u):$(id -g)" --network host -v "$PWD/secrets:/cfg" \
    rclone/rclone:1.76.0 config reconnect gdrive: --config /cfg/rclone.conf
```

rclone asks "Token already configured - replace it?": `y`. Then it asks the question of point 6 of step 2: answer in the same way.
If it asks about a Shared Drive after the sign-in, answer `n`. Then do step 3.

## Remove the access

Do this when somebody else may have a copy of `rclone.conf`, for example when an archive got into other hands.
In your Google account, open the page of the linked applications, <https://myaccount.google.com/linkedapps>,
select the application of step 1, then "Remove access": "If you remove access, the app can’t access your Google Account"
([Google Account Help](https://support.google.com/accounts/answer/13533235)).
The sign-in of every copy of `rclone.conf` then stops working. Then do "Sign in again".
