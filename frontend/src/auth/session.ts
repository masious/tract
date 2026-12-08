// The access token, kept in sessionStorage: it survives a reload and ends with
// the tab. Nothing else about the user is stored; the shell asks `/me`.
import { useSyncExternalStore } from 'react'

const KEY = 'fairtoy.token'
const listeners = new Set<() => void>()

function notify() {
  for (const listener of [...listeners]) listener()
}

export function getToken(): string | null {
  return window.sessionStorage.getItem(KEY)
}

export function setToken(token: string) {
  window.sessionStorage.setItem(KEY, token)
  notify()
}

/** Signs the user out. Safe to call when already signed out. */
export function clearToken() {
  if (getToken() === null) return
  window.sessionStorage.removeItem(KEY)
  notify()
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useToken(): string | null {
  return useSyncExternalStore(subscribe, getToken)
}
