# Installing Uno on Android (Free — No Play Store Needed)

Uno ships as a **real installable Progressive Web App (PWA)** — full-screen, own home-screen icon, zero `.apk` sideloading required, and automatically updates whenever your laptop updates Uno.

## Step 1 — Enable Phone Access on Your Laptop (`backend/.env`)
```env
UNO_HOST=0.0.0.0
UNO_ACCESS_TOKEN=pick-a-long-random-passcode
```
Restart Uno on your laptop (or double-click `installers\windows\install_uno.bat`).

> **Away from home?** Install free **Tailscale** on both your laptop and Android phone — use the laptop's private Tailscale IP (`http://100.x.y.z:8787`) safely from anywhere with zero port forwarding!

## Step 2 — Install on Android (Chrome)
1. Open **`http://<laptop-ip>:8787`** in Chrome on Android.
2. Tap the **Install Uno** button in the top bar (or Chrome menu `⋮` → **Install app / Add to Home screen**).
3. Uno appears in your app drawer as a standalone app with the hanging top-right mascot!

## Step 3 — Voice Activation (`"Uno lets work"`)
- Open Uno and toggle **Wake: ON** (hands-free browser listener waits for **`"Uno lets work"`**).
- Note: Mobile Chrome pauses mic listening when the screen locks for privacy. For lock-screen voice activation, pair an Android **HTTP Shortcut** app widget sending `POST http://<laptop-ip>:8787/api/chat` with `{"text":"Uno lets work"}` and header `Authorization: Bearer <UNO_ACCESS_TOKEN>`.

*(Want a native `.apk` wrapper later? We can wrap this exact PWA via **Bubblewrap/TWA** or **Capacitor** in one step once you want Android background services.)*
