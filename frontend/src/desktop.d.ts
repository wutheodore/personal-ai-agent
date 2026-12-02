export {}

declare global {
  interface Window {
    agentDesktop?: {
      getConnection(): Promise<{ token: string }>
    }
  }
}
