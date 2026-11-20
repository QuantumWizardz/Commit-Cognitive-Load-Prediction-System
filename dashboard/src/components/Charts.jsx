// dashboard/src/components/Charts.jsx — simple flat charts made with plain HTML/CSS (no chart library).
import { formatDateTime, formatMinutes, formatTime, CONDITION_LABELS } from "../format.js";

/** Horizontal hatched bars, e.g. time per category. items: [{ name, minutes }] */
export function BarList({ items, emptyText = "No data yet." }) {
  if (!items || items.length === 0) return <p className="empty">{emptyText}</p>;
  const largest = Math.max(...items.map((item) => item.minutes), 1);
  return (
    <div className="bars">
      {items.map((item) => (
        <div className="bar-row" key={item.name}>
          <span>{item.name}</span>
          <div className="bar-track" role="img" aria-label={`${item.name}: ${formatMinutes(item.minutes)}`}>
            <div className="bar-fill" style={{ width: `${(item.minutes / largest) * 100}%` }} />
          </div>
          <span className="bar-value">{formatMinutes(item.minutes)}</span>
        </div>
      ))}
    </div>
  );
}

/**
 * Vertical bars per day.
 * days: [{ label, value }]; format turns a value into its label text (default: minutes);
 * maximum = the value of a full-height bar (default: the largest value, e.g. 100 for load scores).
 */
export function DayColumns({ days, format = formatMinutes, maximum }) {
  const largest = maximum || Math.max(...days.map((day) => day.value), 1);
  return (
    <div className="columns">
      {days.map((day) => (
        <div className="column" key={day.label} title={`${day.label}: ${format(day.value)}`}>
          <span>{day.value ? format(day.value) : ""}</span>
          <div className="column-fill" style={{ height: `${(day.value / largest) * 80}%` }} />
          <span>{day.label}</span>
        </div>
      ))}
    </div>
  );
}

/** Legend chips for the three conditions. */
export function ConditionLegend() {
  return (
    <div className="row">
      {Object.entries(CONDITION_LABELS).map(([key, label]) => (
        <span className="chip" key={key}><span className={`dot ${key}`} />{label}</span>
      ))}
    </div>
  );
}

/**
 * Draw yesterday and today on one elapsed-time axis. All bounds are Unix seconds from the same report.
 */
export function Timeline({ bands, start, midnight, end }) {
  const span = end - start;
  const position = (ts) => `${((ts - start) / span) * 100}%`;

  return (
    <div>
      <div className="timeline" role="img" aria-label={`Working conditions from ${formatDateTime(start)} to ${formatDateTime(end)}. The dashed line marks midnight.`}>
        {bands.map((band) => (
          <div
            key={band.start}
            className={`band ${band.condition}`}
            title={`${CONDITION_LABELS[band.condition]} · ${formatDateTime(band.start)} – ${formatDateTime(band.end)}`}
            style={{ left: position(band.start), width: `${((band.end - band.start) / span) * 100}%` }}
          />
        ))}
        <span className="timeline-midnight" style={{ left: position(midnight) }} title={`Midnight · ${formatDateTime(midnight)}`} />
      </div>
      <div className="timeline-axis">
        <span>{formatDateTime(start)}</span>
        <span>{formatTime(start + span / 2)}</span>
        <span>{formatDateTime(end)}</span>
      </div>
    </div>
  );
}
