export class OperationCancelled extends Error {
  constructor() {
    super('Operation stopped by user.')
    this.name = 'OperationCancelled'
  }
}

export async function requestStop(
  token: string,
  operationId: string,
): Promise<boolean> {

  const response = await fetch(
    `/api/operations/${encodeURIComponent(operationId)}/cancel`,
    {
      method: 'POST',

      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/json',
      },

      cache: 'no-store',
      redirect: 'error',
      credentials: 'omit',

      signal: AbortSignal.timeout(5000),
    },
  )

  if (response.status === 404) {
    // The operation may already have finished.
    return false
  }

  if (response.status !== 202) {

    throw new Error(
      `Stop request failed: HTTP ${response.status}`,
    )
  }

  return true
}
