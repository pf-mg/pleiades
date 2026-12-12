/**
 * Pleiades: make number and date formatting independent of the machine's locale.
 *
 * Node takes its default locale from the operating system (on Windows it ignores LANG and
 * LC_ALL), so on a pt-BR machine `(1234).toLocaleString()` gives "1.234" while the tests
 * written upstream expect "1,234". Calls that name a locale are untouched.
 */
const DEFAULT_LOCALE = "en-US";

const localeOrDefault = (locales: unknown) =>
  locales === undefined || (Array.isArray(locales) && locales.length === 0) ? DEFAULT_LOCALE : locales;

type LocaleMethod = (this: unknown, locales?: unknown, options?: unknown) => string;

const wrap = (prototype: object, method: string) => {
  const native = (prototype as Record<string, LocaleMethod>)[method];
  Object.defineProperty(prototype, method, {
    configurable: true,
    writable: true,
    value: function (this: unknown, locales?: unknown, options?: unknown) {
      return native.call(this, localeOrDefault(locales), options);
    },
  });
};

wrap(Number.prototype, "toLocaleString");
wrap(BigInt.prototype, "toLocaleString");
for (const method of ["toLocaleString", "toLocaleDateString", "toLocaleTimeString"]) {
  wrap(Date.prototype, method);
}

for (const name of ["NumberFormat", "DateTimeFormat"] as const) {
  const Native = Intl[name] as unknown as new (...args: unknown[]) => unknown;
  Object.defineProperty(Intl, name, {
    configurable: true,
    writable: true,
    value: new Proxy(Native, {
      construct: (target, args, newTarget) => Reflect.construct(target, [localeOrDefault(args[0]), args[1]], newTarget),
      apply: (target, thisArg, args) =>
        Reflect.apply(target as unknown as (...a: unknown[]) => unknown, thisArg, [localeOrDefault(args[0]), args[1]]),
    }),
  });
}
