// The journeys a conversation can start from: one list, for the conversations and the dashboard.
export const JOURNEYS = ["ask", "check", "discover", "taxonomy", "ventilate", "bundles", "capitalise", "profile"];

// `chosen` (the conversations only): the journey picked for the message being written.
export function JourneyRows({ t, chosen, disabled, about = false, onPick, children }) {
  return (
    <ul class={`rows journeys${about ? "" : " titles"}`} data-testid="journeys">
      {JOURNEYS.map((id) => (
        <li key={id}>
          <button
            type="button"
            class="open"
            aria-pressed={chosen === undefined ? undefined : chosen === id}
            disabled={disabled}
            onClick={() => onPick(id)}
          >
            <span class="what">
              {about ? <strong>{t(`dialogue.journey_${id}`)}</strong> : t(`dialogue.journey_${id}`)}
              {about && <span class="muted">{t(`dialogue.about_${id}`)}</span>}
            </span>
          </button>
        </li>
      ))}
      {children}
    </ul>
  );
}
