# Signing and notarisation

The packages built by `packaging/build.py` and by CI are **unsigned**. They
run, but the operating system warns first:

- **Windows**: SmartScreen shows "Windows protected your PC". Choose *More info → Run anyway*.
- **macOS**: Gatekeeper blocks a downloaded unsigned app. Right-click
  `TigerPet.app` → *Open* → *Open* (on macOS 15 and later: try to open it
  once, then *System Settings → Privacy & Security → Open Anyway*).
  PyInstaller gives the arm64 build an ad-hoc signature, which the Apple
  silicon loader requires, but that is not a Developer ID signature.
- **Linux**: no signing is expected for a portable tarball. Publish a SHA-256
  checksum next to it.

Signing needs certificates that cost money and belong to a person or
organisation, so none of this is automated here. Once you have them, the steps
are below.

## Windows (Authenticode)

You need a code-signing certificate. Since 2023 these are issued on hardware
tokens or cloud HSMs; Azure Trusted Signing is the simplest choice for CI.

```powershell
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 `
  /f path\to\cert.pfx /p <password> dist\TigerPet.exe
signtool verify /pa /v dist\TigerPet.exe
```

Sign `TigerPet.exe` **before** it is zipped. With Azure Trusted Signing, use
the `azure/trusted-signing-action` step in the workflow instead of `signtool /f`.
A new certificate still builds SmartScreen reputation over time.

## macOS (Developer ID + notarisation)

You need an Apple Developer account, a *Developer ID Application* certificate
in the keychain, and an app-specific password or App Store Connect API key for
`notarytool`.

```bash
APP=dist/TigerPet.app
IDENTITY="Developer ID Application: Your Name (TEAMID)"

# 1. Sign everything inside out, with the hardened runtime.
codesign --force --deep --options runtime --timestamp --sign "$IDENTITY" "$APP"
codesign --verify --strict --verbose=2 "$APP"

# 2. Notarise (upload a zip, wait for Apple's verdict).
ditto -c -k --keepParent "$APP" TigerPet-notarise.zip
xcrun notarytool submit TigerPet-notarise.zip --keychain-profile tigerpet-notary --wait

# 3. Staple the ticket so it also opens offline, then re-zip for release.
xcrun stapler staple "$APP"
spctl --assess --type execute --verbose "$APP"
ditto -c -k --keepParent "$APP" dist/TigerPet-1.2.0-macos-$(uname -m).zip
```

`--deep` is acceptable for a PyInstaller bundle. If notarisation complains about
a nested binary, sign the files in `Contents/Frameworks` and
`Contents/Resources` one by one first, then the app. Python needs no extra
hardened-runtime entitlements for TigerPet, because it loads no unsigned code
at runtime.

In CI, import the certificate into a temporary keychain from an encrypted
secret (for example with `apple-actions/import-codesign-certs`), store the
notary credentials as secrets, and run the commands above after
`packaging/build.py` and before the upload step.

## Checksums

Whatever the platform, publish checksums with each release:

```bash
shasum -a 256 dist/TigerPet-1.2.0-*  > SHA256SUMS.txt
```
