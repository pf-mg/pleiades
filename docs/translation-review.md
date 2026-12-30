# Translation review

The Pleiades Panel ships four languages: English (United States), Portuguese (Brazil), Spanish (Spain) and Chinese (Simplified). The tags are `en-US`, `pt-BR`, `es-ES` and `zh-CN`.

## What was translated by machine

The Spanish (`es-ES.json`) and Chinese (`zh-CN.json`) locale files of the Panel were produced by machine translation of `en.json`. A native speaker has not reviewed them. Do not call them final before that review.

The Portuguese file (`pt-BR.json`) keeps the texts that were written by hand for the screens of the Panel (navigation, sign-in, home, the account menu and every `pleiades.*` text). The keys that the hand translation did not cover were filled in by machine, so that every language holds every key of `en.json`.

Placeholders (`{{name}}`), rich-text tags (`<0>`, `<strong>`) and `$t(...)` references are copied unchanged from English, and a test (`src/i18n/locales/parity.test.ts`) fails when a translation changes them.

## Texts that fall back to English

A key whose machine translation could not be produced, or whose text has no letters to translate (numbers, symbols), keeps the English text in the other languages. This keeps the key sets equal. A reviewer finds them by comparing a locale file with `en.json`: the value is identical.

## How to review

1. Open `gateway/litellm/ui/litellm-dashboard/src/i18n/locales/es-ES.json` or `zh-CN.json` next to `en.json`.
2. Check the screens an administrator sees first: navigation, sign-in, home, the account menu and every text under `pleiades.`.
3. Check that product terms stay in English where the Panel keeps them (see `src/i18n/untranslated`).
4. Keep every placeholder and tag. Run `npx vitest run src/i18n` from the Panel directory before committing.

Record the reviewer and the date at the end of this file when a language is reviewed.
