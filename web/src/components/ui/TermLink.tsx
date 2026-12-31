import { Link } from "react-router-dom";

import { GLOSSARY_TERMS } from "../../app/glossary";

type TermLinkProps = {
  /** A glossary entry id. Unknown ids render nothing rather than a dead link. */
  term: string;
  /** What the reader sees beside it, so the accessible name says which metric. */
  label?: string;
};

/** The "?" beside a metric, linking to that metric's glossary entry.
 *
 * A glossary reachable only from the navigation is a glossary for people who
 * already know which term confuses them. Putting the link where the number is
 * turns "what is A:C 1.1?" into one click instead of a search.
 *
 * Unknown terms render nothing: a link that lands on an empty anchor is worse
 * than no link, and this way a typo in a call site is invisible to the reader
 * rather than broken for them.
 */
export function TermLink({ term, label }: TermLinkProps) {
  if (!GLOSSARY_TERMS.has(term)) return null;
  const name = label ?? GLOSSARY_TERMS.get(term) ?? term;
  return (
    <Link className="ui-term-link" to={`/glossary#${term}`} title={`${name}：說明`}>
      <span aria-hidden="true">?</span>
      <span className="visually-hidden">{`${name} 的說明`}</span>
    </Link>
  );
}
