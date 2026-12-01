# greenApple for iPhone

A small native companion to the web app. It does the things a phone is best at:

- **History:** your recent confirmed payments.
- **Add:** a quick payment (purchase, income, refund or reimbursement), Unclassified or with one category.
- **Scan:** the system document scanner (auto-crop, several pages), or photos from the library. Each scan is uploaded as one receipt for the backend to read.
- **Account:** the signed-in email, switching ledgers, and signing out.

Reports, targets, claims, receipt review and settings stay in the web app.

It is a thin client. The backend checks every request and does all money logic. The app only validates input and formats amounts it receives.

## Security

- Sign-in is Supabase email and password, or Continue with Google, plus your authenticator code: the same accounts and invite-only allowlist as the web app. It calls Supabase Auth's REST API directly, so there are no third-party dependencies. Google runs in the system sign-in sheet (`ASWebAuthenticationSession`, private session) with PKCE; it returns to `greenapple://auth-callback`, which must be in the Supabase redirect allowlist (docs/OPERATIONS.md section 2).
- Tokens are kept in the Keychain, on this device only and only while it's unlocked. Refresh tokens rotate on every refresh.
- The app locks whenever it goes to the background. Face ID or the device passcode unlocks it, and the app-switcher snapshot is covered.
- Network calls use an ephemeral session: no disk cache and no cookies. Re-encoding scans to JPEG drops photo metadata, location included.
- Like the web app, it only works with Tailscale on.

## Setup

1. Copy `ios/Config.example.plist` to `ios/GreenApple/Config.plist` (git-ignored) and fill in:
   - `APIOrigin`: your Serve URL, `https://<host>.<tailnet>.ts.net`
   - `SupabaseURL` and `SupabasePublishableKey`: the same values as the frontend's `NEXT_PUBLIC_SUPABASE_*`. Only ever the publishable key.
2. Open `ios/GreenApple.xcodeproj` in Xcode.

### Run in the Simulator (free, no time limit)

Choose an iPhone simulator and press Run. The Mac needs Tailscale on. The simulator has no camera, so use **Choose photos** to try uploads.

### Run on your iPhone with a free Apple ID

1. Xcode → Settings → Accounts: add your Apple ID.
2. Select the GreenApple target → Signing & Capabilities:
   - set Team to your Personal Team;
   - change Bundle Identifier to something unique, e.g. `com.yourname.greenapple`.
3. Connect the iPhone and select it as the destination. Turn on Developer Mode when the phone asks (Settings → Privacy & Security).
4. Press Run. On the phone, trust the developer under Settings → General → VPN & Device Management.

A free-account install expires after **7 days**; press Run again to renew it. The paid Apple Developer Program ($99/year) removes the expiry and enables TestFlight.

## Develop

```sh
make check-ios        # GreenAppleCore unit tests (swift test) + simulator build
```

- `GreenAppleCore/` holds the API, auth, session and money code, tested with `swift test` on the Mac.
- `GreenApple/` holds the SwiftUI screens. The Xcode project syncs that folder, so new Swift files are picked up without editing the project.
