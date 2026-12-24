// Start a job through the app session and wait for its end: the result, or the job's error thrown.
const ENDED = new Set(["succeeded", "failed", "cancelled", "interrupted"]);

export async function runJob(call, method, params, { pause = 500, onProgress = () => {} } = {}) {
  const { job_id } = await call(method, params);
  for (;;) {
    const job = await call("job.status", { job_id });
    if (job.progress) onProgress(job.progress);
    if (ENDED.has(job.state)) {
      if (job.state === "succeeded") return job.result;
      const error = new Error(job.error?.message || job.state);
      error.code = job.error?.code || job.state;
      error.data = job.error?.data;
      throw error;
    }
    await new Promise((done) => setTimeout(done, pause));
  }
}
