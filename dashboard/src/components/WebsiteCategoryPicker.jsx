// dashboard/src/components/WebsiteCategoryPicker.jsx — the category picker for one website.
// - Sites decided page by page from the title (youtube.com …, from /api/… "title_decided_domains")
//   get no picker: one category would override every video's title.
// - Sites with a saved correction (in "domain_rules") also offer "Automatic", which removes the rule
//   so the built-in rule or the page titles decide again (past time keeps its category).
import { api } from "../api.js";

const AUTOMATIC = "__automatic__";

/** True if `domain` or a parent domain is decided by page title (youtube.com covers m.youtube.com). */
export function isTitleDecided(domain, titleDecided = []) {
  return titleDecided.some((site) => domain === site || domain.endsWith(`.${site}`));
}

/**
 * In:  domain, its current category, the categories the user can pick, titleDecided and domainRules
 *      (lists from the API), onSaved() after a change and onError(message) when it fails.
 */
export default function WebsiteCategoryPicker({ domain, category, categories, titleDecided = [], domainRules = [], onSaved, onError }) {
  if (isTitleDecided(domain, titleDecided)) {
    return <span className="label" title="Each page is categorised from its title">By page title</span>;
  }

  async function change(event) {
    const chosen = event.target.value;
    try {
      if (chosen === AUTOMATIC) await api("DELETE", "/api/domain-rules", { domain });
      else await api("PUT", "/api/domain-rules", { domain, category: chosen });
      onSaved(chosen === AUTOMATIC);
    } catch (problem) {
      onError(problem.message);
    }
  }

  return (
    <select value={category} onChange={change} aria-label={`Category for ${domain}`}>
      {categories.includes(category) ? null : <option>{category}</option>}
      {categories.map((name) => <option key={name}>{name}</option>)}
      {domainRules.includes(domain) && <option value={AUTOMATIC}>Automatic (remove my rule)</option>}
    </select>
  );
}
