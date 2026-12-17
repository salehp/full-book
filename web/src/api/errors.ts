// One error type for every failed call, from the network or from the mock.
// It lives in its own file so the mock can use it without importing the client.

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly body?: unknown,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}
