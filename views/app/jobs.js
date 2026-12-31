// Follow a job through the app session until its end: the result, or the job's error thrown. null
// when `live` says that the screen is gone: the job goes on without it.
const ENDED = new Set(["succeeded", "failed", "cancelled", "interrupted"]);

export async function followJob(call, job_id, { pause = 500, onProgress = () => {}, live = () => true } = {}) {
  for (;;) {
    const job = await call("job.status", { job_id });
    if (!live()) return null;
    if (job.progress) onProgress({ ...job.progress, waiting: job.waiting });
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

export async function runJob(call, method, params, options) {
  const { job_id } = await call(method, params);
  return followJob(call, job_id, options);
}
