# Full Book: the brand on one page

## Name

**Full Book.** An advisor's book is the list of customers they are responsible for. Most of a bank's book never gets a plan, because nobody has the time. Full Book means every household in the book gets one.

## Idea

A ledger with every line filled in, and the last line left for a signature.

- The mark is a ledger page seen flat: two columns of three lines, all filled. The last line is brass. It is the one that waits for a person.
- The rail on the left is the spine of the book: deep green cloth with a brass double rule.
- The page is paper. Plans read like a document, not a dashboard: hairline rules, not boxes.
- Brass marks two things only: the agent's own words, and things that wait on a person.
- Rust means one thing only: a refusal.

The wordmark is set in Fraunces, "Full" upright and "Book" in italic. It is drawn in SVG in `Wordmark.tsx`. The mark on its own is the favicon.

## Palette

All values are tokens in `tokens.css`. Contrast is the WCAG 2 ratio, worked out from the hex values.

| Token | Hex | Used for | Contrast |
|---|---|---|---|
| `--paper` | `#F5F0E6` | Page background | |
| `--paper-raised` | `#FBF8F2` | Panels, dialogs, inputs | |
| `--paper-sunk` | `#ECE5D6` | Tracks, quiet fills | |
| `--ink` | `#1A1F1B` | Text | 14.7 on paper, 15.8 on raised |
| `--ink-2` | `#454C46` | Secondary text | 7.8 on paper, 7.0 on sunk |
| `--ink-3` | `#5F665F` | Labels, captions | 5.2 on paper, 5.6 on raised, 4.7 on sunk |
| `--rule` | `#D8CFBD` | Hairlines | decoration |
| `--rule-strong` | `#B9AE98` | Section rules | decoration |
| `--field` | `#8A8271` | Edge of inputs and buttons | 3.4 on paper, 3.6 on raised |
| `--green` | `#1D4B39` | Brand colour, links, primary button, "passed" | 8.7 on paper, 8.0 on its tint, paper text on it 9.4 |
| `--green-deep` | `#123327` | The rail | paper text on it 13.0 |
| `--green-tint` | `#E2EADD` | Selected statement, passed checks | |
| `--brass` | `#A9802F` | The agent's mark, rules, meters | 3.2 on paper, so graphics only |
| `--brass-ink` | `#76561A` | Brass-coloured text | 5.9 on paper, 5.4 on its tint |
| `--brass-light` | `#D2A85A` | Brass on the rail | 6.2 on deep green |
| `--brass-tint` | `#F1E6CC` | "Waiting on a person" | |
| `--rust` | `#9C3A1E` | Refusals | 6.1 on paper, 5.5 on its tint |
| `--rust-tint` | `#F4E1D8` | Refusal background | ink on it 13.2 |
| `--slate` | `#34556B` | Requests for data | 7.0 on paper, 6.3 on its tint |
| `--slate-tint` | `#DFE7EA` | Data-request background | |

Every text pairing is 4.5 or more. Colour never carries meaning alone: each tag has a word, each refusal says "Refused", and the two chart lines differ by dash as well as colour.

## Type

Three families, bundled with the app through `@fontsource`, so it works offline.

| Role | Family | Where |
|---|---|---|
| Serif | Fraunces (variable, with optical size) | Headlines, the statements of a plan, large figures |
| Sans | Instrument Sans (variable) | Interface text, labels, buttons |
| Mono | IBM Plex Mono | Ids, amounts in tables, timestamps |

Numbers are tabular and lining wherever they line up. Money is US dollars with thousands separators and no cents from $1,000 up. Dates read "20 Jan 2027". The functions are in `src/lib/format.ts` and nothing else formats a number.

Sizes run 12, 13, 15 (body), 17, 22, 30, 42. Space is a 4px grid: 4, 8, 12, 16, 24, 32, 48, 72.

## Components

`components.tsx` holds the whole kit: `Button`, `ButtonLink`, `Tag`, `LaneTag`, `StatusTag`, `Eyebrow`, `Kbd`, `Money`, `Cite` (the numbered citation mark), `AgentLabel` (the brass diamond), `Note`, `Dialog`, `Loading`, `EmptyState`, `ErrorState`. Screens are built from these and from the tokens. Focus is always visible: a 2px green outline, brass on the rail. Motion is short and stops when the reader asks for reduced motion.

## Voice

Three rules.

1. **Say the thing, with the number.** Short sentences. No adjectives doing the work of a figure.
   - Yes: "Liquid cash is $214,000, about 22 months of spending."
   - No: "This household has a substantial cash position."
2. **Say what is not known.** An estimate is called an estimate, on the same line.
   - Yes: "About $60,000 is probably held there. Inferred, confirm with the customer."
   - No: "The customer holds $60,000 at Larkspur Securities."
3. **Words, not codes.** No raw enum or id where a person expects words. Ids appear as small mono text beside the words.
   - Yes: "Refused by the cash-floor rule", with `R3-cash-floor` beneath.
   - No: "DENY R3".

Also: no exclamation marks, no "please", no "oops". An error says what failed and what to do next.

## How the agent speaks

The agent is marked by a brass diamond and is never dressed up as a person. It has no name and no avatar.

- **It reports, it does not sell.** "Investing $105,000 in Balanced Growth keeps cash above the floor." It never says "I recommend" or "great opportunity".
- **Every statement cites a record.** The numbers after a statement open the record behind it. A statement with no record is dropped by the evidence check and shown, struck through, with the reason.
- **It shows its refusals.** When policy refuses a proposal, the screen says which rule, with what numbers, and what the most allowed would be. The refused proposal stays on the plan as a struck-through line.
- **It asks.** What it could not settle from the records is listed as questions for the advisor, in the agent's own words.
- **It does not decide.** The agent prepares. The advisor approves. The interface says "the agent" for one and uses the advisor's name for the other.
- **It is honest about what it is.** When the scripted model wrote a plan, the plan says so.
