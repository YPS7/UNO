# Installing Uno on iOS (Free — No Xcode / Mac / App Store Needed)

Because Apple restricts installing unsigned `.ipa` files without Xcode + signing, the cleanest free personal install is **Uno's standalone iOS Web App (PWA)** plus **iOS Shortcuts** for voice wake!

## Step 1 — Enable Phone Access on Your Laptop (`backend/.env`)
```env
UNO_HOST=0.0.0.0
UNO_ACCESS_TOKEN=pick-a-long-random-passcode
```
Restart Uno on your laptop. For access outside your home Wi-Fi, install free **Tailscale** on both your laptop and iPhone and use your laptop's `100.x.y.z` address.

## Step 2 — Install on iPhone / iPad (Safari)
1. Open **`http://<laptop-ip>:8787`** in **Safari** (must be Safari on iOS).
2. Tap the **Share** button (`□↑`) → **Add to Home Screen** → **Add**.
3. Launch **Uno** from your Home Screen — it opens full-screen without Safari's address bar!

## Step 3 — `"Hey Siri, Uno lets work"` Shortcut (Optional, Super Clean!)
1. Open the **Shortcuts** app → `+` (New Shortcut) → name it **`Uno lets work`**.
2. Add action: **Dictate Text** (prompt: *"What should Uno do?"*) — or skip straight to Step 3 for a pure wakeup!
3. Add action: **Get Contents of URL**:
   - **URL:** `http://<laptop-ip>:8787/api/chat`
   - **Method:** `POST`
   - **Headers:** `Content-Type: application/json` and `Authorization: Bearer <UNO_ACCESS_TOKEN>`
   - **Request Body (JSON):** `{"text": "Uno lets work"}` *(or pass Dictated Text)*
4. Add action: **Show Result** (or **Speak Text** on `reply`!).
5. Now saying **"Hey Siri, Uno lets work"** wakes Uno on your laptop **and** drops the hanging mascot down on your screen!
