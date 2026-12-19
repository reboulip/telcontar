// The two transports of a view over a scripted answer: `calls` receives what the view sends.
import { expect } from "vitest";
import { appTransport, createTransport } from "../shared/adapter.js";

export const adapters = {
  bridge(view, id, data, calls, after = data) {
    const envelope = (of) => ({ view, id, kb: "kb-1", lang: "en", data: of });
    class FakeApp {
      async connect() {
        const meta = { view, id, kb: "kb-1", lang: "en", token: "bridge-token" };
        queueMicrotask(() => this.ontoolresult({ _meta: { "telcontar/view": meta } }));
      }
      async callServerTool({ name, arguments: args }) {
        calls.push({ name, ...args });
        return { structuredContent: envelope(args.action === "load" ? data : after) };
      }
    }
    return createTransport({ page: view, App: FakeApp, location: { search: "" } });
  },
  local(view, id, data, calls, after = data) {
    const envelope = (of) => ({ view, id, kb: "kb-1", lang: "en", data: of });
    const fetch = async (url, init) => {
      expect(init.headers["X-Tct-Token"]).toBe("link-token");
      if (!init.method) return { ok: true, json: async () => envelope(data) };
      calls.push({ url, action: url.split("/").at(-1), ...JSON.parse(init.body) });
      return { ok: true, json: async () => envelope(after) };
    };
    const location = { search: "?t=link-token", pathname: `/ui/${view}/${id}` };
    return createTransport({ page: view, location, fetch });
  },
  app(view, id, data, calls, after = data) {
    const envelope = (of) => ({ view, id, kb: "kb-1", lang: "en", data: of });
    const call = async (method, params) => {
      expect(params).toMatchObject({ kb: "kb-1", view, id });
      if (method === "view.load") return envelope(data);
      expect(method).toBe("view.act");
      calls.push({ action: params.action, ...params });
      return envelope(after);
    };
    return appTransport({ view, id, kb: "kb-1", call });
  },
};
