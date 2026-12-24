// A view opened from a list, with the way back to the list (`to` names it).
export function Opened({ t, navigate, to, children }) {
  return (
    <section>
      <button type="button" class="back" data-testid="back" onClick={() => navigate({ obj: "" })}>
        {to || t("app.back")}
      </button>
      {children}
    </section>
  );
}
