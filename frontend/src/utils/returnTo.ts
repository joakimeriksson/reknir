const KEY = 'reknir_return_to'

/** Remember the page someone was on its way to when they had to log in, such as a link to a proposal. */
export function rememberPage(): void {
  sessionStorage.setItem(KEY, window.location.pathname + window.location.search)
}

/** The remembered page, once. Never another site: the browser reads // and /\ as the start of an address to one. */
export function takeRememberedPage(): string {
  const page = sessionStorage.getItem(KEY)
  sessionStorage.removeItem(KEY)
  return page && /^\/(?![/\\])/.test(page) ? page : '/'
}
