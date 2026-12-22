// Sends a photo or video to a job's record. Google Cloud Run refuses any
// request over 32 MB, so a bigger video goes straight to file storage with
// a link the server makes for that one file, and the server is then told
// to add it (backend/app/evidence_store.py, upload_link).
export const DIRECT_UPLOAD_BYTES = 25 * 1024 * 1024;

const DIRECT_TIMEOUT_MS = 10 * 60 * 1000;

const sendToStorage = async ({ url, method, headers }, file) => {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), DIRECT_TIMEOUT_MS);

  try {
    const response = await fetch(url, { method, headers, body: file, signal: controller.signal });

    if (!response.ok) {
      throw new Error(`refused (${response.status})`);
    }
  } catch (failure) {
    console.error('Video upload failed:', failure);
    throw new Error("Couldn't upload the video. Please check your connection and try again.");
  } finally {
    clearTimeout(timer);
  }
};

/**
 * Adds the file to `form`: the file itself, or the ID of one already sent
 * straight to storage. `askForLink({ content_type, size })` calls the
 * server's upload-link endpoint.
 */
export const attachEvidence = async (form, file, name, askForLink) => {
  if (file.type.startsWith('video/') && file.size > DIRECT_UPLOAD_BYTES) {
    let link = null;

    try {
      link = await askForLink({ content_type: file.type, size: file.size });
    } catch (error) {
      // A server from before upload links: send it the file as before
      if (error.status !== 404 && error.status !== 405) throw error;
    }

    if (link?.direct) {
      await sendToStorage(link, file);
      form.append('upload_id', link.upload_id);
      return;
    }
  }

  form.append('file', file, file.name || name);
};
