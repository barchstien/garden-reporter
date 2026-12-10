# Privacy policy of potager-backup

Last updated: 2026-12-10.

## What potager-backup is

potager-backup is the name of the Google application under which the backup of garden-reporter uploads its archives to Google Drive.
garden-reporter records measurements of a garden (soil humidity, luminosity, temperature, water flow) on a server at home.
Its backup makes an archive of these measurements and of the configuration of the server every day,
and uploads it to the Google Drive of the owner of the server, so that the data survives the loss of the server.
The upload is done by [rclone](https://rclone.org/drive/), under the Google account of the owner, who is the only user of the application.
[collector/GOOGLE-DRIVE.md](collector/GOOGLE-DRIVE.md) describes the setup.

## Which Google data the application accesses

The application requests one permission (scope) only: `https://www.googleapis.com/auth/drive.file`.
With it, Google gives the application access to the files that it created, and to no other file of the Google Drive.
The application requests no other scope, so it has no access to the email address, the profile or any other data of the Google account.

With this access, the backup does 4 things, in the folder `garden-reporter-backups` that it creates in Google Drive:

- it uploads each new archive, a file named `garden-<date>_<time>.tar.gz`;
- it lists the archives of the folder;
- it deletes the old archives: it keeps the newest archive of each of the 7 most recent days, 5 most recent weeks and 12 most recent months;
- it downloads one archive, when the owner asks for it to restore the server.

## Where the data is stored, and who receives it

The archives are stored on the server of the owner and in the folder `garden-reporter-backups` of the owner's Google Drive.
The authorization that Google gives to the application (the token) is stored in the file `collector/secrets/rclone.conf` on the server,
and in each archive, so that an archive is enough to rebuild the server.

The data goes only between the server of the owner and Google Drive.
The application sends no data to anybody else: it has no server of its own, no analytics and no advertising,
and it sells or shares no data.

The use and transfer of information received from Google APIs by the application adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

## How to remove the access and the data

To remove the access of the application to Google Drive, open <https://myaccount.google.com/linkedapps>,
select potager-backup, then "Remove access". The token stored on the server and in the archives then stops working.
To delete the data, delete the folder `garden-reporter-backups` in Google Drive, and the folder `collector/backups/` on the server.

## Contact

For a question about this policy, open an issue at <https://github.com/barchstien/garden-reporter/issues>.
