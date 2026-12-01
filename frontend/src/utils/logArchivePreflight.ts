import { BlobReader, ZipReader } from '@zip.js/zip.js/lib/zip-core-custom.js'

export interface AttachmentInspection {
  bytes: number | null
  metadata: boolean | null
  rarIssue?: 'encrypted' | 'volume'
}

const unknown: AttachmentInspection = { bytes: null, metadata: null }

// A very large directory can be checked by the server. Never read payloads
// or allocate an unbounded buffer just to produce a composer hint.
class DirectoryReader extends BlobReader {
  override async readUint8Array(offset: number, length: number) {
    if (length > 8 * 1024 * 1024) throw new Error('Directory exceeds browser inspection budget')
    return super.readUint8Array(offset, length)
  }
}

async function inspectZip(file: File): Promise<AttachmentInspection> {
  const reader = new ZipReader(new DirectoryReader(file))
  try {
    let bytes = 0
    let metadata = false
    for await (const entry of reader.getEntriesGenerator()) {
      if (entry.directory) continue
      bytes += entry.uncompressedSize
      if (entry.filename.split('/').pop() === 'metadata.json') metadata = true
    }
    return { bytes: Number.isSafeInteger(bytes) ? bytes : null, metadata }
  } finally {
    await reader.close()
  }
}

interface RarBlock {
  next: number
  bytes: number
  end?: boolean
  issue?: AttachmentInspection['rarIssue']
}

// Read just the fixed fields needed to skip to the next block. Unfamiliar
// blocks, links, and unknown lengths defer the decision to the server.
function headerCrc(view: DataView, start: number, end: number): number {
  let crc = 0xffffffff
  for (let i = start; i < end; i++) {
    crc ^= view.getUint8(i)
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
  }
  return (crc ^ 0xffffffff) >>> 0
}

function rar4Block(header: DataView): RarBlock | null {
  const type = header.getUint8(2)
  const flags = header.getUint16(3, true)
  const length = header.getUint16(5, true)
  if (length < 7 || length > header.byteLength) return null
  if ((headerCrc(header, 2, length) & 0xffff) !== header.getUint16(0, true)) return null
  if (type === 0x73) {
    const issue = flags & 0x80 ? 'encrypted' : flags & 1 ? 'volume' : undefined
    return { next: length, bytes: 0, issue }
  }
  if (type === 0x7b) return { next: length, bytes: 0, end: true }
  if (type !== 0x74 || length < 32 || flags & 0x0800) return null
  if (flags & 7) return { next: length, bytes: 0, issue: flags & 4 ? 'encrypted' : 'volume' }
  let packed = header.getUint32(7, true)
  let unpacked = header.getUint32(11, true)
  if (flags & 0x100) {
    if (length < 40) return null
    packed += header.getUint32(32, true) * 2 ** 32
    unpacked += header.getUint32(36, true) * 2 ** 32
  } else if (unpacked === 0xffffffff) return null
  const unixMode = header.getUint32(28, true) & 0xf000
  const directory = (flags & 0xe0) === 0xe0
  if (!directory && header.getUint8(15) === 3 && unixMode !== 0x8000) return null
  return { next: length + packed, bytes: directory ? 0 : unpacked }
}

function rar5Block(header: DataView): RarBlock | null {
  let pos = 4 // skip header CRC
  function readInt() {
    let result = 0
    for (let shift = 0; shift < 53; shift += 7) {
      const byte = header.getUint8(pos++)
      result += (byte & 127) * 2 ** shift
      if (!(byte & 128) && Number.isSafeInteger(result)) return result
    }
    throw new Error('Unsupported RAR integer')
  }
  const length = readInt()
  const headerEnd = pos + length
  if (headerEnd > header.byteLength || headerCrc(header, 4, headerEnd) !== header.getUint32(0, true)) return null
  const type = readInt()
  const flags = readInt()
  const extra = flags & 1 ? readInt() : 0
  const packed = flags & 2 ? readInt() : 0
  const next = headerEnd + packed
  if (pos + extra > headerEnd) return null
  if (type === 4) return { next, bytes: 0, issue: 'encrypted' }
  if (type === 1) {
    const archiveFlags = readInt()
    if (pos + extra > headerEnd) return null
    return { next, bytes: 0, issue: archiveFlags & 1 ? 'volume' : undefined }
  }
  if (type === 5) return { next, bytes: 0, end: true }
  if (type === 3) return { next, bytes: 0 } // service record
  if (type !== 2) return null
  if (flags & 0x18) return { next, bytes: 0, issue: 'volume' }
  const fileFlags = readInt()
  const unpacked = readInt()
  if (fileFlags & 8 || pos + extra > headerEnd) return null
  // Extra records can mark an encrypted file, link or file version.
  if (extra) {
    let offset = headerEnd - extra
    while (offset < headerEnd) {
      pos = offset
      const recordSize = readInt()
      offset = pos + recordSize
      const recordType = readInt()
      if (pos > offset || offset > headerEnd) return null
      if (recordType === 1) return { next, bytes: 0, issue: 'encrypted' }
      if (recordType === 4 || recordType === 5) return null
    }
  }
  return { next, bytes: fileFlags & 1 ? 0 : unpacked }
}

async function inspectRar(file: File, signature: Uint8Array): Promise<AttachmentInspection> {
  if (![0x52, 0x61, 0x72, 0x21, 0x1a, 0x07].every((b, i) => signature[i] === b)) return unknown
  const v5 = signature[6] === 1 && signature[7] === 0
  if (!v5 && signature[6] !== 0) return unknown
  let offset = v5 ? 8 : 7
  let bytes = 0
  for (let blocks = 0; blocks < 4096 && offset < file.size; blocks++) {
    const prefix = await file.slice(offset, offset + 512).arrayBuffer()
    const block = v5 ? rar5Block(new DataView(prefix)) : rar4Block(new DataView(prefix))
    if (!block || block.next <= 0 || offset + block.next > file.size) return unknown
    if (block.issue) return { ...unknown, rarIssue: block.issue }
    offset += block.next
    bytes += block.bytes
    if (!Number.isSafeInteger(bytes)) return unknown
    if (block.end) return offset === file.size ? { bytes, metadata: null } : unknown
  }
  return unknown
}

export async function inspectLogAttachment(file: File): Promise<AttachmentInspection> {
  try {
    const name = file.name.toLowerCase()
    // These formats are copied verbatim by the workspace, including XLSX.
    if (/\.(xlsx?|xlsm|pcap0?)$/.test(name)) return { bytes: file.size, metadata: null }
    const prefix = new Uint8Array(await file.slice(0, 512).arrayBuffer())
    if (name.endsWith('.rar') || prefix[0] === 0x52 && prefix[1] === 0x61 && prefix[2] === 0x72 && prefix[3] === 0x21) {
      return await inspectRar(file, prefix)
    }
    if (name.endsWith('.zip') || prefix[0] === 0x50 && prefix[1] === 0x4b) return await inspectZip(file)
    if (/\.(tar|tgz|gz|bz2|xz|7z)$/.test(name)) return unknown
    // A binary archive can have a nonstandard extension. Only use the on-disk
    // length when the sample looks like an ordinary text log.
    if (prefix.every(byte => byte === 9 || byte === 10 || byte === 13 || byte >= 32)) {
      return { bytes: file.size, metadata: null }
    }
  } catch {
    // Malformed, truncated and unsupported directories get server-side validation.
  }
  return unknown
}

export function exceedsExtractLimit(results: AttachmentInspection[], limit: number | null): boolean {
  return limit !== null && results.reduce((sum, file) => sum + (file.bytes ?? 0), 0) > limit
}
