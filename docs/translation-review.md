# Translation review

The Pleiades Panel ships four languages: English (United States), Portuguese (Brazil), Spanish (Spain) and Chinese (Simplified). The tags are `en-US`, `pt-BR`, `es-ES` and `zh-CN`.

## What was translated by machine

The Spanish (`es-ES.json`) and Chinese (`zh-CN.json`) locale files of the Panel were produced by machine translation of `en.json`. A native speaker has not reviewed them. Do not call them final before that review.

The Portuguese file (`pt-BR.json`) keeps the texts that were written by hand for the screens of the Panel (navigation, sign-in, home, the account menu and every `pleiades.*` text). The keys that the hand translation did not cover keep the English text for now, so that every language holds every key of `en.json`.

Placeholders (`{{name}}`), rich-text tags (`<0>`, `<strong>`) and `$t(...)` references are copied unchanged from English, and a test (`src/i18n/locales/parity.test.ts`) fails when a translation changes them.

## Coverage when this file was written

The free machine translation service rate limited the job before it finished. Of the 15,821 texts of `en.json` that contain letters, the following are translated. The rest keep the English text, so every key exists in every language and the parity tests pass.

| Language | Translated | Still in English |
|---|---|---|
| `es-ES` | 9,622 | 6,199 |
| `zh-CN` | 684 | 15,137 |
| `pt-BR` | 851 | 14,970 |

The translated texts of `zh-CN` and `pt-BR` are the screens that belong to Pleiades (`pleiades.*`, navigation, account menu, sign-in and About). For `es-ES` they are those screens and about 5,500 other texts of the upstream dashboard. A text that is identical to English can also be a product name or a code word that is meant to stay in English, so the numbers above are an upper bound of what is missing.

To finish the job, run the machine translation again for the three files and review the result. The job translates only texts that are still identical to English.

## Texts that fall back to English

A key whose machine translation could not be produced, or whose text has no letters to translate (numbers, symbols), keeps the English text in the other languages. This keeps the key sets equal. A reviewer finds them by comparing a locale file with `en.json`: the value is identical.

## How to review

1. Open `gateway/litellm/ui/litellm-dashboard/src/i18n/locales/es-ES.json` or `zh-CN.json` next to `en.json`.
2. Check the screens an administrator sees first: navigation, sign-in, home, the account menu and every text under `pleiades.`.
3. Check that product terms stay in English where the Panel keeps them (see `src/i18n/untranslated`).
4. Keep every placeholder and tag. Run `npx vitest run src/i18n` from the Panel directory before committing.

Record the reviewer and the date at the end of this file when a language is reviewed.
