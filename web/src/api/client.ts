export class ApiError extends Error {
  constructor(public readonly status: number, message = 'Request failed') {
    super(message)
  }
}

export function get<T>(path: string): Promise<T> {
  return request<T>(path)
}

export function postJson<T>(path: string, data: unknown, headers: Record<string, string> = {}): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify(data),
  })
}

export function postWithCsrf(path: string, csrfToken: string): Promise<void> {
  return request<void>(path, {
    method: 'POST',
    headers: { 'X-CSRF-Token': csrfToken },
  })
}

export function putJsonWithCsrf<T>(
  path: string,
  data: unknown,
  csrfToken: string,
): Promise<T> {
  return request<T>(path, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrfToken,
    },
    body: JSON.stringify(data),
  })
}

export function postJsonWithCsrf<T>(
  path: string,
  data: unknown,
  csrfToken: string,
  headers: Record<string, string> = {},
): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrfToken,
      ...headers,
    },
    body: JSON.stringify(data),
  })
}

export function deleteWithCsrf(path: string, csrfToken: string): Promise<void> {
  return request<void>(path, {
    method: 'DELETE',
    headers: { 'X-CSRF-Token': csrfToken },
  })
}

export function startRefresh<T>(key: string, firstRun = false): Promise<T> {
  return request<T>(firstRun ? '/refresh?first_run=true' : '/refresh', {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
  })
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api/v1' + path, init)
  await checkResponse(response)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

async function checkResponse(response: Response): Promise<void> {
  if (!response.ok) {
    if ([404, 409, 422, 503].includes(response.status)) {
      const body = await response.json().catch(() => undefined)
      if (typeof body?.detail === 'string') throw new ApiError(response.status, body.detail)
    }
    throw new ApiError(response.status)
  }
}

export async function postJsonStream<T>(
  path: string,
  data: unknown,
  headers: Record<string, string>,
  onDelta: (text: string) => void,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch('/api/v1' + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify(data), signal,
  })
  await checkResponse(response)
  if (!response.body) throw new ApiError(503, 'The response stream is unavailable.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      signal?.throwIfAborted()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      buffer = buffer.replace(/\r\n/g, '\n')
      let end = buffer.indexOf('\n\n')
      while (end !== -1) {
        const frame = buffer.slice(0, end)
        buffer = buffer.slice(end + 2)
        const lines = frame.split('\n')
        const event = lines.find((line) => line.startsWith('event: '))?.slice(7)
        const payload = lines.filter((line) => line.startsWith('data: ')).map((line) => line.slice(6)).join('\n')
        if (payload && event) {
          const parsed: unknown = JSON.parse(payload)
          if (event === 'delta') {
            if (typeof parsed !== 'string') throw new ApiError(503, 'Invalid response stream.')
            onDelta(parsed)
          } else if (event === 'error') {
            if (typeof parsed === 'object' && parsed !== null && 'status' in parsed && 'message' in parsed &&
              typeof parsed.status === 'number' && typeof parsed.message === 'string') {
              throw new ApiError(parsed.status, parsed.message)
            }
            throw new ApiError(503, typeof parsed === 'string' ? parsed : 'The response could not be completed.')
          } else if (event === 'complete') {
            if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
              throw new ApiError(503, 'Invalid response stream.')
            }
            return parsed as T
          }
        }
        end = buffer.indexOf('\n\n')
      }
      if (done) throw new ApiError(503, 'The response stream ended unexpectedly.')
    }
  } finally {
    try {
      await reader.cancel()
    } finally {
      reader.releaseLock()
    }
  }
}

export type CvDocumentFormat = 'pdf' | 'docx' | 'odt'

const cvMediaTypes: Record<CvDocumentFormat, string> = {
  pdf: 'application/pdf',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  odt: 'application/vnd.oasis.opendocument.text',
}

export function previewDocument<T>(file: File, kind: CvDocumentFormat, token: string, signal: AbortSignal) {
  return request<T>('/candidate/cv/' + kind, {
    method: 'POST',
    headers: {
      'X-CSRF-Token': token,
      'Content-Type': cvMediaTypes[kind],
    },
    body: file,
    signal,
    cache: 'no-store',
  })
}
