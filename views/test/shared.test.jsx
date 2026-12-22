// The pieces every page uses: words that agree with a number, and the Markdown of an answer.
import { cleanup, render } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { problem, speak, translator } from "../shared/i18n.js";
import { Markdown } from "../shared/Markdown.jsx";

afterEach(cleanup);

describe("translator", () => {
  it("agrees a word with its number, zero being singular in French only", () => {
    const say = (lang, count) => translator(lang)("journal.batch_line", { count });
    expect([say("en", 0), say("en", 1), say("en", 2)]).toEqual(["0 files", "1 file", "2 files"]);
    expect([say("fr", 0), say("fr", 1), say("fr", 2)]).toEqual(["0 fichier", "1 fichier", "2 fichiers"]);
  });

  it("shows a code it does not know as it is", () => {
    const t = translator("en");
    expect(t.code("plan.reason_", "exact_duplicate")).toBe("exact copy");
    expect(t.code("plan.reason_", "brand_new")).toBe("brand_new");
  });
});

describe("Markdown", () => {
  it("draws lists, headings, code and emphasis, and never reads HTML", () => {
    const text = "Two **sure**:\n\n- one\n\n- `two`\n## Next\n<img src=x>\n```\n- raw\n```";
    const { container } = render(<Markdown text={text} />);
    expect(container.querySelectorAll("ul li")).toHaveLength(2);
    expect(container.querySelector("strong").textContent).toBe("sure");
    expect(container.querySelector("h3").textContent).toBe("Next");
    expect(container.querySelector("img")).toBe(null);
    expect(container.textContent).toContain("<img src=x>");
    expect(container.querySelector("pre").textContent).toBe("- raw");
  });
});

describe("a sentence of the engine", () => {
  const fr = translator("fr");
  it("is said in the user's language", () => {
    expect(fr.said("Place documents in the taxonomy, version 2")).toBe("Ranger les documents selon le plan de classement, version 2");
    expect(fr.said("Capitalisation: archive 1, trash 25")).toBe("Archiver 1 document et en mettre 25 à la corbeille");
    expect(fr.said("Claude Code: write the telcontar server entry in /home/a/.claude.json")).toContain("ajouter telcontar dans /home/a/.claude.json");
    expect(fr.said("provider work: PROBLEM unauthorized: no key answers")).toContain("ne répond pas");
  });
  it("stays as it is when no pattern knows it", () => {
    expect(fr.said("Ranger mes photos")).toBe("Ranger mes photos");
    expect(fr.said(null)).toBe(null);
  });
});

describe("a refusal", () => {
  it("speaks the user's language, whatever the engine wrote", () => {
    speak("fr");
    expect(problem({ code: "kb_read_only", message: "the base is open read-only" })).toBe("Cette base est ouverte en lecture seule. (kb_read_only)");
    expect(problem({ code: "invalid_argument", message: "/x is not a folder" })).toBe("/x n'est pas un dossier. Vérifiez son chemin. (invalid_argument)");
    expect(problem({ code: "from_a_newer_server", message: "New words" })).toContain("Un problème est survenu dans telcontar.");
    expect(problem(new TypeError("Failed to fetch"))).toContain("telcontar ne répond pas.");
    speak("en");
  });
});

describe("a date", () => {
  it("is written the French way on the first of the month", () => {
    expect(translator("fr").day("2025-12-01T12:00:00Z")).toBe("1er décembre 2025");
    expect(translator("fr").day("2025-12-11T12:00:00Z")).toBe("11 décembre 2025");
    expect(translator("de").day("2025-12-01T12:00:00Z")).toBe("1. Dezember 2025");
  });
});
