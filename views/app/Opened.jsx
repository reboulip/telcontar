// A view opened from a list, with the way back to the list (`to` names it, `obj` is its address in the screen).
export function Opened({ t, navigate, to, obj = "", children }) {
  return (
    <section>
      <button type="button" class="back" data-testid="back" onClick={() => navigate({ obj })}>
        {to || t("app.back")}
      </button>
      {children}
    </section>
  );
}
