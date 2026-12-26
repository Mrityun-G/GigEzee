# Speech-to-text (Sarvam)

The voice buttons in the customer app (home, search and GigEzee AI) record a
clip of up to 25 seconds, and the API sends it to
[Sarvam](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) to
turn into words, in English, Tamil or Kannada. The recording isn't stored by
GigEzee.

## Turn it on

1. Sign in at [dashboard.sarvam.ai](https://dashboard.sarvam.ai) and make an API
   key. Copy it. Never paste it in a chat, a screenshot or the repository.
2. In [Cloud Shell](https://console.cloud.google.com/?project=gigezee-518310&cloudshell=true),
   once this is merged to `main` and deployed:

   ```bash
   cd ~/GigEzee && git checkout main && git pull && bash deploy/gcp/deploy.sh sarvam
   ```

3. Paste the key when asked. It stays hidden while you paste.

The step checks the key with Sarvam first, and changes nothing if Sarvam refuses
it. It then saves the key in `backend/.env` and Secret Manager and restarts the
API with it. To replace the key, run the same step again.

The websites switch as soon as they are next opened. So do Android apps, which
already record: no rebuild is needed for them to use Sarvam.

## When it isn't used

- Until the key is added, everything works as before: the browser's own speech
  recognition on the websites, and Gnani in the Android app.
- If Sarvam is down or out of credit, the next tap on the websites uses the
  browser's own recognition. The Android app asks people to type.
- People who aren't signed in use the browser's own recognition.
- Phone bookings (Twilio) recognise speech themselves and don't use Sarvam. The
  phone booking simulator uses the browser.

## What it costs

₹0.49 a minute plus GST, counted by the second, with ₹100 of free credit for a
new account ([Sarvam's prices](https://docs.sarvam.ai/api/pricing.md), checked
26 December 2026). A 10-second request is about 8 paise.
