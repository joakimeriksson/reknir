const KEY = 'reknir_return_to'

/** Remember the page someone was on its way to when they had to log in, such as a link to a proposal. */
export function rememberPage(): void {
  sessionStorage.setItem(KEY, window.location.pathname + window.location.search)
}

/** The remembered page, once. */
export function takeRememberedPage(): string {
  const page = sessionStorage.getItem(KEY)
  sessionStorage.removeItem(KEY)
  return page ?? '/'
}
