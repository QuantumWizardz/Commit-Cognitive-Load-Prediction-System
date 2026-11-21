// dashboard/src/format.js — small helpers to turn numbers into friendly text.

export const MINUTES_PER_HOUR = 60;
export const DAYS_IN_WEEK = 7;
const LATE_NIGHT_ENDS_HOUR = 4;
const EARLY_ENDS_HOUR = 7;
const MORNING_ENDS_HOUR = 12;
const AFTERNOON_ENDS_HOUR = 17;
const EVENING_ENDS_HOUR = 21;

/** 125 -> "2 h 5 min", 40 -> "40 min" */
export function formatMinutes(minutes) {
  const total = Math.round(minutes || 0);
  const hours = Math.floor(total / MINUTES_PER_HOUR);
  const rest = total % MINUTES_PER_HOUR;
  return hours ? `${hours} h ${rest} min` : `${rest} min`;
}

/** unix seconds -> "14:05" */
export function formatTime(unixSeconds) {
  return new Date(unixSeconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** unix seconds -> "Tue 24 Nov, 14:05" */
export function formatDateTime(unixSeconds) {
  return new Date(unixSeconds * 1000).toLocaleString([], {
    weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

const GREETINGS = {
  lateNight: ["Up late, {name}?", "Burning the midnight oil, {name}?", "Still at it, {name}?"],
  early:     ["Up early, {name}?", "Early start, {name}", "Rise and shine, {name}"],
  morning:   ["Good morning, {name}", "Morning, {name}", "Fresh start, {name}"],
  afternoon: ["Good afternoon, {name}", "How's the day going, {name}?"],
  evening:   ["Good evening, {name}", "Evening, {name}", "Winding down, {name}?"],
  night:     ["Working late, {name}?", "Late session, {name}?"],
};

/** The time-of-day slot for a date: "lateNight" (0–3), "early" (4–6), "morning", "afternoon", "evening", "night" (21–23). */
export function greetingSlot(date = new Date()) {
  const hour = date.getHours();
  if (hour < LATE_NIGHT_ENDS_HOUR) return "lateNight";
  if (hour < EARLY_ENDS_HOUR) return "early";
  if (hour < MORNING_ENDS_HOUR) return "morning";
  if (hour < AFTERNOON_ENDS_HOUR) return "afternoon";
  if (hour < EVENING_ENDS_HOUR) return "evening";
  return "night";
}

/**
 * A random greeting for the slot, e.g. "Rise and shine, Siya". Without a name the ", {name}" part is
 * dropped ("Up late?"). `pick` returns a number in [0, 1) (replaced in tests).
 */
export function greeting(name, slot = greetingSlot(), pick = Math.random) {
  const list = GREETINGS[slot];
  const template = list[Math.floor(pick() * list.length)];
  return name ? template.replace("{name}", name) : template.replace(/,? ?\{name\}/, "");
}

/** Date -> "2026-11-24" (local date, not UTC). */
export function isoDate(date) {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

/** "2026-11-24" + days -> "2026-12-01" */
export function addDays(iso, days) {
  const [year, month, day] = iso.split("-").map(Number);
  return isoDate(new Date(year, month - 1, day + days));
}

/** The first day of "the last 7 days including today". */
export function lastSevenDaysStart() {
  return addDays(isoDate(new Date()), -(DAYS_IN_WEEK - 1));
}

export const CONDITION_LABELS = { neutral: "Neutral", interruptions: "Interrupted", time_pressure: "Pressured" };
export const STATE_DOT = { Calm: "neutral", Interrupted: "interruptions", Pressured: "time_pressure" };

const ACTION_LABELS = {
  yes: "Accepted",
  auto: "Turned on automatically",
  not_now: "Not now",
  snooze_30: "Snoozed 30 min",
  snooze_60: "Snoozed 60 min",
  dismiss: "Dismissed",
  no_answer: "No answer",
};

/** Stored alert action -> readable text. */
export function actionLabel(action) {
  return ACTION_LABELS[action] || "—";
}

/** "dnd" -> "Do Not Disturb", "break" -> "Break" */
export function alertKindLabel(kind) {
  return kind === "dnd" ? "Do Not Disturb" : "Break";
}
