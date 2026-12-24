# Signing the Android app

Without a fixed key each build is signed with a new throwaway one, and Android
refuses to install it over the last version. Set this up once:

1. Make a key (Android Studio: Build -> Generate Signed App Bundle / APK -> APK -> Create new).
   Keep the .jks file and its passwords somewhere safe and never commit them. If the
   key is lost, the app has to be uninstalled before the next version installs.
2. Turn the .jks into text in PowerShell:
   `[Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\path\release.jks")) | Set-Clipboard`
3. GitHub -> repo Settings -> Secrets and variables -> Actions, add:
   `ANDROID_KEYSTORE_BASE64` (the text from step 2), `ANDROID_KEYSTORE_PASSWORD`,
   `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`.
4. Actions -> the Android build -> Run workflow, on main.

The first signed version needs one last uninstall. Updates install normally after that.
