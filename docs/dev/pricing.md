# Pricing: what is priced, what is not, and how to change a price

Model price notes, dated changes still to make, and the steps for a new or changed price.

## What the logs cannot show

- **Claude Code bills calls it never writes down**, such as its background Haiku calls, and
  compaction summaries before 2.1.340 (newer builds record those exactly, in a file beside
  the transcript). The running totals in its `cost-state` records include them, and the
  difference is added as an estimate: "Requests Claude Code doesn't log" in
  [field-conventions.md](field-conventions.md). A session without that record stays
  a few percent low. Don't estimate one from `compactMetadata` token sizes.
- **`codex-auto-review` has no public price**, so its tokens are counted but cost $0.
- **OpenAI long-context rates are not billed.** The pricing page now states the threshold
  (a prompt over 272K input tokens; the GPT-6.1 Sol model page gives 2x input and cache
  rates and 1.5x output for the whole request), but it is a per-request rule and the
  aggregates are per day and model, so applying it means pricing each request inside
  `parse_codex`. Until then the 35 Codex requests here that passed 272K bill at the
  standard rate.
- **Gemini prices cover the text models only, at the short-prompt Standard rate.** Pro over
  200K input tokens (2x input), audio input, and the Live / TTS / image / embedding / Veo
  models are not priced: they bill audio, image or video tokens at other rates and are
  per-request rules like OpenAI's 272K one. Gemini bills no cache write (only storage per
  hour), so cw is 0. 3.6 to 3.8 Flash doubled on 2027-01-01 to $1.50/$7.50 and $0.15 cached
  (the promo rate is in `PRICE_HISTORY`), confirmed that day for 3.8 and 3.6 on Google's
  [pricing page](https://aistudio.google.com/docs/pricing); 3.7 is no longer listed there.
  **Scheduled:** the same page says cache writes on all Gemini 4 models cost 1.25x the base
  input rate from 2027-01-12. On that day read it again, and check that a log records
  Gemini cache writes at all before pricing them. `_canonicalize` gives every source one
  spelling ("Gemini 3.1 Pro"); `price_of` also tries it, so a row cached under an older
  spelling still prices.
- **Gemini 4 Argon and Carbon are $4/$20 per 1M input/output tokens and $0.20 cached from
  2026-12-01** ($2/$10 and $0.10 through 2026-11-30, now in `PRICE_HISTORY`), confirmed in
  effect on Google's [pricing page](https://aistudio.google.com/docs/pricing) on 2026-12-08.
  Argon is deprecated: from 2026-12-15 Google routes its requests to Carbon, at the same rate.
  `_canonicalize` recognizes both names' display/raw spellings without treating
  audio/image/Live variants as the text model. Implicit caching only; cache storage is not
  modeled.
- **Gemini 4 Hydrogen (`gemini-4-hydrogen`) is $1.50/$7.50 and $0.075 cached**, one rate
  with no prompt-size tier and no dated change, verified against Google's
  [pricing page](https://aistudio.google.com/docs/pricing) on 2026-11-13 (implicit caching
  only). It has a free tier, which the logs cannot tell apart, so it is priced at the paid
  rate like every other model. A new Gemini 4 name needs its word in `_canonicalize`'s
  Gemini rule as well as a `PRICING` row, or every tool keeps the raw id at $0.
- **Gemini 4 Neon (`gemini-4-neon`, launched 2026-11-18) is $3/$15 and $0.15 cached**, one
  rate with no prompt-size tier and no dated change, not on the free tier, verified against
  Google's [pricing page](https://aistudio.google.com/docs/pricing) on 2026-11-19 (implicit
  caching only, so no cache write). Batch/Flex ($1.50/$7.50) and Priority ($5.40/$27) tiers
  are not modeled, like every other vendor's non-standard tiers.
- **MAI Code 2 and MAI Code 2 Flash are promotional until 2027-05-17.** GitHub's
  [models and pricing](https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing)
  lists $0.50 / $2.50 and $0.05 / $0.25 per 1M input/output tokens (cached $0.025 and $0.005),
  verified 2026-11-18, then $1.00 / $5.00 and $0.10 / $0.50 (cached $0.05 and $0.01) from
  2027-05-17. On that day move both current tuples into `PRICE_HISTORY` dated 2027-05-16 and
  put the new rates in `PRICING` — never before. `_canonicalize` maps `mai-code-2`,
  `microsoft/mai-code-2-flash` and the like onto the two names, and the same for
  `MAI-Code-1.1-Flash`; an unlisted MAI version keeps its own spelling and prices at $0.
- **GPT-6.2 Astra ($8 / $40) and Sol ($2 / $10)** launched 2026-11-17 and are priced from
  OpenAI's pricing page at the short-context rate, like 6.1; the >272K and Ultrafast
  rows are not modeled (Ultrafast is 3x Standard through 2027-02-28, then 6x).
- **Claude Opus 5.6 and Sonnet 5.6 (launched 2026-12-21) keep 5.5's rates**: Opus $4 / $20,
  Sonnet $2 / $10, cache writes 1.25x / 2x, cache reads 0.05x ($0.20 and $0.10), verified on
  platform.claude.com's pricing page and release notes on 2026-12-22. 1M context at the flat
  rate. Opus 5.6's fast mode ($8 / $40) is on Google Cloud only at launch, not on the Claude
  API; its `FAST_PRICING` row is Anthropic's published rate (Google-managed Vertex sets its own).
- **GPT-6.3 Astra ($8 / $40, cached $0.40, 30-minute write $10)** is priced from the
  `gpt-6.3-astra` model page and OpenAI's pricing page, verified 2026-12-12 at the
  short-context rate, the same as 6.2 Astra; its Fast row is 2x ($16 / $80). The >272K rows
  ($16 / $60 per request) are not modeled, and it has no Ultrafast mode. **GPT-6.3 Sol is not
  published** (its model page is a 404 and the pricing page has no row), so it keeps its name
  and stays unpriced until OpenAI lists it: add its row from the page then, never a guess.
- **OpenAI's Fast tier is in `FAST_PRICING`** (Codex's `/fast`, service tier "priority";
  OpenAI renamed priority processing to Fast mode on 2026-07-30). The rows come from the Fast
  table on the [pricing page](https://developers.openai.com/api/docs/pricing), verified
  2026-12-09, at the short-context rate. Most rows are 2x Standard; GPT-5.5 is 2.5x and
  GPT-5 Mini 1.8x. Like Claude's fast rows they hold today's rate only: `price_of` never
  dates a "(fast)" row. A Fast-rate change replaces the tuple, and usage before it
  reprices. Ultrafast (6x; GPT-6.2 3x through 2027-02-28) and Flex (Batch rates) are not
  separated yet, so those turns price at Standard. OpenAI can downgrade a Fast request to
  Standard under load and bill it as Standard, but the rollout does not record the tier
  that was actually served.
- **GPT-5.6 Sol's $4 / $20 promotion ended after 2026-11-30.** The pricing page lists $5 /
  $30 again, with $0.50 cached and a $6.25 30-minute write (verified 2026-12-09). The promo
  tuple is in `PRICE_HISTORY` until 2026-11-30.
- **Meta Muse models use the Meta Model API's Standard rates**, verified against Meta's
  [pricing page](https://dev.meta.ai/docs/pricing-rate-limits) on 2026-12-08: Spark 1.1–1.3
  $1.25/$4.25 and $0.15 cached, Wonder 1.0 $4/$20 and $0.20, Ember 1.0 $0.10/$0.50 and $0.004,
  and the Spark 1.2/1.3 Contributor endpoints $0.10/$0.20 and $0.002. Caching is automatic
  with no write charge, so cw is 0. **Muse Ember 1.1 is $0.07/$0.35 and $0.002 cached**,
  priced at that list rate from its release even though Meta's launch promotion makes it free
  through 2026-12-15: the owner chose API-equivalent value over the promotion, the same framing
  as subscription usage. A promotion that waives a price is not a price change, so nothing
  moves into `PRICE_HISTORY` on 2026-12-16. Ember
  1.0 bills a whole request over 200K input tokens at $0.30/$1.50; that per-request tier is
  not modeled. `_canonicalize` maps `muse-<family>-<version>[-contributor]`, `meta/…` and the
  display names onto one spelling, and `vendor_of` files Muse and Llama under **Meta**.
- **Claude's advisor iterations** (`usage.iterations[].type == "advisor_message"`) are not
  priced separately — none exist in any log seen, so their shape can't be verified. Every
  iteration here is a plain `message`, already covered by the response's own `usage`.

## Adding or changing a price

**A model shows $0 / an unknown name** → in `parser.py`, add
`PRICING["<Display Name>"] = (input, output, cache_write_5m, cache_write_1h, cache_read)`
(USD per 1M; OpenAI rows put the cache-write rate in cw5 — 1.25x input where the pricing
page lists one, else 0, which bills at the input rate — 0 in cw1, and the cached rate last), and
make the normalizer map the raw id to that name. Pricing applies at request time — no
re-parse needed for a flat rate; adding request-tier metadata (Haiku 5.5) or changing
a normalizer needs a `CACHE_VERSION` bump and a normal restart
to reparse live logs while preserving archived entries. Never use `--rebuild` for a
routine migration: it discards the durable history.
A new `claude-<tier>-<n>-<m>` id normalises by itself, so only the price row is missing and
nothing warns: the model just costs $0 (Sonnet 5.5 did, for its first day). Diff the vendor's
whole table against `PRICING`, and look for all-zero rows in the payload's `prices`.
Other tools' spellings (OpenCode, Hermes, Cursor, a Copilot model id) go through `_canonicalize`,
whose Claude tier list must name every tier: Fable and Mythos were missing until 5.2, so those
tools priced them at $0. Adding them needed no `CACHE_VERSION` bump: `price_of()` canonicalizes
at request time, so costs were right at once, and the store-based sources reparse whole on
their next change, which renames their rows. Until that change, though, an unchanged session
keeps the old spelling beside the new one, so the same model shows twice (Meta Muse in Copilot
and OpenCode, 2026-12-09). So when `_canonicalize` renames ids that a tool already logged, bump
`_MODEL_NAMES_VERSION`. It makes Copilot, OpenCode, Cursor, Hermes and OpenClaw entries read
once more, keeping what each parser carries over; Claude and Codex name models themselves. Check the vendor's fast-mode table too
(`FAST_PRICING`): a model without a row there prices its fast requests at $0.

**A vendor changed a price** → the new tuple goes in `PRICING` (always today's rate) and the old one moves into `PRICE_HISTORY` with
the last date it applied. `price_of(model, date)` picks by each record's date, so a cut
never re-prices history. Record a change only once it has taken effect — never pre-encode
an announced future price: Sonnet 5's scheduled $3/$15 increase was encoded ahead of time,
then cancelled by Anthropic, and silently overbilled every day after 2026-08-31 by 50%.
