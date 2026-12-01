import { inspectLogAttachment } from './logArchivePreflight'

self.onmessage = async ({ data }: MessageEvent<File[]>) => {
  for (const [index, file] of data.entries()) {
    const result = await inspectLogAttachment(file)
    self.postMessage({ index, result })
  }
}
