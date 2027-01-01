# TokenUsage

## Android app

The app is in [`app/`](app). It installs on Android 12 or later.

To build it, you need JDK 17 and the Android SDK. Set `JAVA_HOME` and `ANDROID_HOME` to their folders, then run:

```sh
./gradlew build
```

This command builds the app, runs Android lint and runs the unit tests. You need no key and no config file. Without the Firebase config file, the app opens but gets no push ID. The APK to install is `app/build/outputs/apk/debug/app-debug.apk`.

To open the project in Android Studio, use version 2026.2.2 or later.

The same command runs on every pull request and every push to `main` that changes a file outside [`backend/`](backend), in [`android-ci.yml`](.github/workflows/android-ci.yml).

### Install the app on a phone

1. On the phone, open the [latest release](https://github.com/OlympusLaboratories/TokenUsage/releases/latest). You need no GitHub login.
2. Download `app-release.apk` and open it.
3. If Android asks, allow the browser to install apps.
4. Open the app and scroll to the end of the page. The last line must show the version of the release. If it does not, you opened an older `app-release.apk`: delete it and download the file again.

A newer version installs over the old one. If the phone has a debug build, uninstall it first, because its signature is different.

### Give the backend the push ID

The backend needs the push ID of your phone to send to it. The phone needs Google Play services.

1. Open the app and tap **Copy**.
2. If Android asks, allow notifications.
3. Store the ID in the Secret Manager entry that the backend reads.

If the ID changes later, the app shows the notification **The push ID changed**. Do the same steps again with the new ID. After you reinstall the app, clear its data or move to a new phone, the ID is also new, but no notification appears.

The push ID is a Firebase installation ID. To send to it, use the `fid` field of the message.

### Add the widget

1. On the phone, touch and hold an empty place on the home screen, then tap **Widgets**.
2. Find **TokenUsage** and drag the widget to the home screen. To change its size, touch and hold it, then drag its edge.

The widget shows **No reading yet** until the first message arrives. After that, it shows your plan and the limits that each provider returned, with the percent used and the time left until the reset. **Updated** is the time of the newest reading. Tap the widget to open the app.

| Size of the widget | What it shows |
|---|---|
| Two or more rows | Claude above Codex, with every line of the table below |
| One row | Claude beside Codex. When there is not enough space for every limit, for example with large text or in a narrow widget, it shows only the limit of each provider that is closest to 100%. |

When a tall widget has no space for every line, it also shows Claude beside Codex.

| The widget shows | Meaning |
|---|---|
| **Old** | The reading is more than 12 minutes old. The tall widget also shows the time of the reading. |
| **Rate limited** or another reason, below the name | The last check failed. The numbers are from the last good reading. With Claude beside Codex, the widget shows only **Failed**. |
| **Next try** | The time when the backend checks this provider again |
| **Reset passed** | The limit was reset after this reading, so the percent is out of date |
| **Credit**, below the bars | A limit is at 100% and credits pay for the work. The line shows [what is left or spent](docs/push-message.md#credits). A widget that shows only one limit of each provider has no credit line. |

[`docs/push-message.md`](docs/push-message.md) defines the message that fills the widget and the app.

### Use the app

- **The graph** shows the use of both limits in this week, and where the 7-day limit is heading:
  - The thick line is the 7-day limit, with one point for every 2 hours.
  - The thin line is the 5-hour limit, with one point for every hour. It rises from 0% and drops back to 0% at each reset. A provider without a 5-hour limit has no thin line.
  - The dashed line is even use of the 7-day limit, which reaches 100% at the reset.
  - The dotted line shows where the 7-day limit is at the reset if the pace of the last 24 hours continues. It stops at the top of the graph when that is more than 100%. It is not there in the first 24 hours of a week, or while the backend has less than 24 hours of readings.

  A line has a gap when the backend had no reading. The thin line also stops while no 5-hour window is open.
- **Below the graph** are two paces of the 7-day limit, in percent per day: the recent pace, and the pace that uses exactly the rest by the reset. While the recent pace covers less than 24 hours, the app says how much. The recent pace can be off by about 1% a day, because the providers send whole percents.
- **Theme**, under **Settings**, is **Match device**, **Light** or **Dark**. It changes the app and the widget.
- **A notice at the top** shows when GitHub has a newer version. **Download** opens the [latest release](https://github.com/OlympusLaboratories/TokenUsage/releases/latest). The app looks for a new version each time it opens.
- **The last line of the page**, under **Settings**, is the version of the app.

### Get an alert at 90%

An alert tells you that a limit reached 90%. The phone shows it as a notification such as **Claude 5-hour limit: 90% used**, with the reset time below it. You do not need the widget for this, and the app can be closed. Credits never cause an alert.

- The app must be allowed to show notifications. Android 13 and later ask when you tap **Copy** in the app.
- To mute only these alerts, turn off **Limit alerts** in the notification settings of the app.
- After you use **Force stop** on the app, no message arrives until you open the app again.

### Send test readings

[`send_test_messages.py`](tools/send_test_messages.py) sends test messages and tells you what the widget must show after each one. You need Python 3.9 or later, the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) and an account that can send messages in the Firebase project. The account also needs the permission `serviceusage.services.use` in that project, which the role **Service Usage Consumer** contains.

1. Add the widget to the home screen, make it at least two rows tall, and keep the home screen open.
2. On the computer, sign in.

   ```sh
   gcloud auth login
   ```

3. In the folder of this repository, start the script.

   ```sh
   python3 tools/send_test_messages.py
   ```

4. Paste the project ID. It is in the [Firebase console](https://console.firebase.google.com/), under **Project settings**.
5. Paste the push ID from the app.
6. Press Enter to send a message, and compare the widget with the text in the terminal. Do this for each message.

The test numbers stay on the widget until the next real reading arrives.

### Send a test alert

[`send_test_alert.py`](tools/send_test_alert.py) sends one alert for the Claude 5-hour limit. It needs the same tools and account as the [test readings](#send-test-readings), and does not change the widget.

1. Open the app, tap **Copy**, and allow notifications if Android asks.
2. Swipe the app away from the recent apps. Do not use **Force stop**.
3. On the computer, sign in.

   ```sh
   gcloud auth login
   ```

4. In the folder of this repository, start the script.

   ```sh
   python3 tools/send_test_alert.py
   ```

5. Paste the project ID and the push ID, then press Enter. The phone shows one notification with the text from the terminal.

### Send a test message

This message is a notification. It does not fill the widget.

1. Copy the push ID from the app, then go to the home screen of the phone. A test message does not show while the app is open.
2. In the [Firebase console](https://console.firebase.google.com/), open **Messaging** and make a new notification campaign.
3. Enter a message text and select **Send test message**.
4. Paste the push ID and select **Test**. The phone shows the message as a notification from TokenUsage.

### Release a version

Only an admin of the repository can push a version tag. The release signs all the code in the tagged commit, so read the changes first.

1. List the changes since the last version, with the newest first. Read each one.

   ```sh
   git fetch origin
   git log --oneline --no-abbrev-commit "$(git describe --tags --abbrev=0 --match 'v*' origin/main)..origin/main"
   ```

2. Tag the newest commit that you read. Replace `COMMIT` with the long ID from its line, and `v1.2.0` with the new version. Do not use `origin/main` here, because it can move to a commit that you did not read.

   ```sh
   git tag -m v1.2.0 v1.2.0 COMMIT
   git push origin v1.2.0
   ```

[`release-android.yml`](.github/workflows/release-android.yml) then builds a signed APK and publishes it in a GitHub release. The tag must be `v` and three numbers. The first must be below 10000, and the last two must be below 100. Make each version higher than the last one, because Android refuses to install a lower version over a higher one.

You cannot replace the APK of a published version. You also cannot use its version number again, even if you delete the release. To correct a mistake, release a higher version. This needs the [immutable releases setting](#make-releases-immutable).

### Limit who can use the signing key

Do this one time, before you store the signing key. You must be an admin of the repository. These settings are only in GitHub, not in a file of this repository.

Never store the signing key as a repository secret. A workflow on any branch can read a repository secret.

1. Make the `release` environment, which holds the signing key.

   ```sh
   gh api -X PUT repos/OlympusLaboratories/TokenUsage/environments/release -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'
   ```

2. Let only version tags use the environment.

   ```sh
   gh api repos/OlympusLaboratories/TokenUsage/environments/release/deployment-branch-policies -f 'name=v*' -f type=tag
   ```

3. Let only an admin make, move or delete a tag. The rule covers all tags, because a release on any tag can become the latest release. Role 5 is the admin role.

   ```sh
   gh api repos/OlympusLaboratories/TokenUsage/rulesets --input - <<< '{
     "name": "All tags",
     "target": "tag",
     "enforcement": "active",
     "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
     "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}],
     "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
   }'
   ```

### Make releases immutable

Do this one time. You must be an admin of the repository. This setting is only in GitHub, not in a file of this repository. It protects only the versions that you publish after you turn it on. The older versions, v0.1.0 to v0.9.0, were locked separately.

1. Turn on the setting.

   ```sh
   gh api -X PUT repos/OlympusLaboratories/TokenUsage/immutable-releases
   ```

2. Check the setting. The command must print `true`.

   ```sh
   gh api repos/OlympusLaboratories/TokenUsage/immutable-releases --jq .enabled
   ```

### Create the signing key

Do this one time, on a Mac with `mise` and `gh`. Every release must use the same key. If you lose the key, you must uninstall the app before you can install a newer version.

If your password manager has the item `TokenUsage Android signing key` with an attached file, the key exists. Do not make a new one, because the installed app refuses an update that has a different key. Save the attached file as `~/tokenusage-upload.jks`, then start at step 3.

1. In your password manager, make a new item with the title `TokenUsage Android signing key`. Generate a password of 20 or more letters and numbers, and save the item.

2. Create the key. Paste the password when the command asks for it, then paste it again.

   ```sh
   mise exec java@temurin-17.0.19+10 -- keytool -genkeypair -keystore ~/tokenusage-upload.jks -alias tokenusage -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=TokenUsage"
   ```

3. Store the key in the `release` environment on GitHub.

   ```sh
   base64 -i ~/tokenusage-upload.jks | gh secret set ANDROID_UPLOAD_KEYSTORE --env release -R OlympusLaboratories/TokenUsage
   ```

4. Store the name of the key.

   ```sh
   gh secret set ANDROID_KEY_ALIAS --env release -R OlympusLaboratories/TokenUsage --body tokenusage
   ```

5. Store the password. Paste it when the command asks for it.

   ```sh
   gh secret set ANDROID_KEYSTORE_PASSWORD --env release -R OlympusLaboratories/TokenUsage
   ```

6. Store the same password again under the second name. This type of key file has only one password.

   ```sh
   gh secret set ANDROID_KEY_PASSWORD --env release -R OlympusLaboratories/TokenUsage
   ```

7. Show the key file in Finder.

   ```sh
   open -R ~/tokenusage-upload.jks
   ```

8. Attach the file to the password manager item from step 1. This is your backup.

9. List the secrets of the environment.

   ```sh
   gh secret list --env release -R OlympusLaboratories/TokenUsage
   ```

   It must show these four names:
   - `ANDROID_KEYSTORE_PASSWORD`
   - `ANDROID_KEY_ALIAS`
   - `ANDROID_KEY_PASSWORD`
   - `ANDROID_UPLOAD_KEYSTORE`

10. List the secrets of the repository.

    ```sh
    gh secret list -R OlympusLaboratories/TokenUsage
    ```

    It must not show any of those four names. If it shows one, delete that copy, because a workflow on any branch can read it. Replace `NAME` with the name of the secret.

    ```sh
    gh secret delete NAME -R OlympusLaboratories/TokenUsage
    ```

### Store the Firebase config

Do this one time. A release stops with an error if this secret is missing. The config is public in the APK, but it must not be in this repository.

1. In a terminal, open the Terraform folder that creates the Firebase app. Then prepare it.

   ```sh
   mise exec terraform@1.12.2 -- terraform init
   ```

2. Store the config in the GitHub secrets. The output is already in base64.

   ```sh
   mise exec terraform@1.12.2 -- terraform output -raw google_services_json_base64 | gh secret set ANDROID_GOOGLE_SERVICES_JSON -R OlympusLaboratories/TokenUsage
   ```

3. Open the [secrets page](https://github.com/OlympusLaboratories/TokenUsage/settings/secrets/actions). It must show `ANDROID_GOOGLE_SERVICES_JSON`.

## Protect the main branch

Do this one time. You must be an admin of the repository. This setting is only in GitHub, not in a file of this repository.

The rule stops every direct push to `main`, also from an admin. A pull request can merge only when:

- The checks `android`, `backend` and `tools` passed.
- An account with write access approved the last push. The account that made the push cannot approve it.

1. Make the rule. App 15368 is GitHub Actions, so only a workflow can report these checks.

   ```sh
   gh api repos/OlympusLaboratories/TokenUsage/rulesets --input - <<< '{
     "name": "Main branch",
     "target": "branch",
     "enforcement": "active",
     "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
     "rules": [
       {"type": "non_fast_forward"},
       {"type": "pull_request", "parameters": {
         "required_approving_review_count": 1,
         "dismiss_stale_reviews_on_push": true,
         "require_last_push_approval": true,
         "require_code_owner_review": false,
         "required_review_thread_resolution": false
       }},
       {"type": "required_status_checks", "parameters": {
         "strict_required_status_checks_policy": false,
         "required_status_checks": [
           {"context": "android", "integration_id": 15368},
           {"context": "backend", "integration_id": 15368},
           {"context": "tools", "integration_id": 15368}
         ]
       }}
     ]
   }'
   ```

2. Check the rule. The command must print `android`, `backend` and `tools`.

   ```sh
   gh api repos/OlympusLaboratories/TokenUsage/rules/branches/main --jq '.[].parameters.required_status_checks[]?.context'
   ```

Never add `paths` or `paths-ignore` to the `pull_request` trigger of a required check. A check that does not start blocks the merge.

If nobody can approve an urgent change, turn the rule off for that merge:

1. Open the [rulesets page](https://github.com/OlympusLaboratories/TokenUsage/settings/rules) and select **Main branch**.
2. Set the enforcement status to **Disabled** and select **Save changes**.
3. Merge the pull request.
4. Set the enforcement status to **Active** again and select **Save changes**.
