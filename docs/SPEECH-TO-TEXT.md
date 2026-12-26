# Speech-to-text (Azure)

The voice buttons in the customer app (home, search and GigEzee AI) record a
clip of up to 25 seconds. The API sends it to
[Microsoft Azure Speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-speech-to-text-short)
to turn into words, in English, Tamil or Kannada. GigEzee doesn't store the
recording.

## Turn it on

1. In the [Azure portal](https://portal.azure.com/#create/Microsoft.CognitiveServicesSpeechServices),
   create a **Speech service**:
   - Region: **Central India**
   - Pricing tier: **Free F0**. The other one, Standard S0, charges from the
     first minute.
2. Open it, go to **Keys and Endpoint** and copy **KEY 1**. Never paste it in a
   chat, a screenshot or the repository.
3. In [Cloud Shell](https://console.cloud.google.com/?project=gigezee-518310&cloudshell=true),
   once this is merged to `main` and deployed:

   ```bash
   cd ~/GigEzee && git checkout main && git pull && bash deploy/gcp/deploy.sh azure-speech
   ```

4. Press Enter for the region, then paste the key. It stays hidden while you
   paste.

The step checks the key with Azure first, and changes nothing if Azure refuses
it. It then saves the key in `backend/.env` and Secret Manager and restarts the
API with it. To replace the key, run the same step again.

The websites switch as soon as they are next opened. So do Android apps, which
already record: they don't need a rebuild.

## What the free plan gives

- [5 hours of audio a month](https://azure.microsoft.com/en-in/pricing/details/speech),
  about 1,800 requests of 10 seconds.
- [One request at a time](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-services-quotas-and-limits),
  so clips wait in line, for up to 10 seconds.
- Past the 5 hours, Azure refuses requests until the next month instead of
  charging.

Checked 26 December 2026.

## When Azure isn't used

- Without an Azure key, everything works as before: the browser's own speech
  recognition on the websites, and Gnani in the Android app.
- If Azure fails or its free hours run out, the next tap on the websites uses
  the browser's own recognition. The Android app can't listen for itself, so its
  clip goes to Sarvam or Gnani if they have a key. **Those charge for it.**
- People who aren't signed in use the browser's own recognition.
- Phone bookings (Twilio) recognise speech themselves. The phone booking
  simulator uses the browser.

## Sarvam instead

[Sarvam](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) is
built in too: `bash deploy/gcp/deploy.sh sarvam` asks for a key from
[dashboard.sarvam.ai](https://dashboard.sarvam.ai). It costs ₹0.49 a minute plus
GST, with ₹100 of free credit for a new account
([prices](https://docs.sarvam.ai/api/pricing.md)). While Azure has a key, Sarvam
is only asked when Azure fails.
