// The transports of a view over a scripted answer: `calls` receives what the view sends. `host`
// runs the view's real ext-apps App against the SDK's own host side (AppBridge), the MCP Apps
// test host of app-runtime.md acceptance 1, over an in-memory link instead of an iframe.
import { App } from "@modelcontextprotocol/ext-apps";
import { AppBridge } from "@modelcontextprotocol/ext-apps/app-bridge";
import { expect } from "vitest";
import { appTransport, createTransport } from "../shared/adapter.js";

export const heard = []; // the messages a view sent the host's conversation

function linked() {
  const end = (other) => ({
    async start() {},
    async send(message) {
      queueMicrotask(() => other().onmessage?.(structuredClone(message)));
    },
    async close() {},
  });
  const one = end(() => two);
  const two = end(() => one);
  return [one, two];
}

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
  host(view, id, data, calls, after = data) {
    const envelope = (of) => ({ view, id, kb: "kb-1", lang: "en", data: of });
    const [inView, inHost] = linked();
    const host = new AppBridge(null, { name: "test-host", version: "1" }, { serverTools: {} });
    host.oncalltool = async ({ name, arguments: args }) => {
      calls.push({ name, ...args });
      return { content: [], structuredContent: envelope(args.action === "load" ? data : after) };
    };
    host.onmessage = async ({ content }) => {
      heard.push(content[0].text);
      return {};
    };
    const meta = { view, id, kb: "kb-1", lang: "en", token: "bridge-token" };
    host.oninitialized = () => host.sendToolResult({ content: [], _meta: { "telcontar/view": meta } });
    host.connect(inHost);
    class InHost extends App {
      connect() {
        return super.connect(inView);
      }
    }
    return createTransport({ page: view, App: InHost, location: { search: "" } });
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
