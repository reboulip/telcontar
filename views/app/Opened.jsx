// A view opened from a list, with the way back to the list.
export function Opened({ t, navigate, children }) {
  return (
    <section>
      <button type="button" data-testid="back" onClick={() => navigate({ obj: "" })}>
        {t("app.back")}
      </button>
      {children}
    </section>
  );
}
