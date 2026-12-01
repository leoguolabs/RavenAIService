import { describe, expect, it } from 'vitest'
import { BlobReader, BlobWriter, ZipWriter } from '@zip.js/zip.js/lib/zip-core-custom.js'
import { exceedsExtractLimit, inspectLogAttachment } from './logArchivePreflight'

async function zip(zip64: boolean) {
  const writer = new ZipWriter(new BlobWriter(), { level: 0, zip64 })
  await writer.add('nested/metadata.json', new BlobReader(new Blob(['{}'])))
  await writer.add('trace.log', new BlobReader(new Blob(['hello'])))
  return new File([await writer.close()], 'logs.zip')
}

// Stored RAR fixtures containing a single three-byte file named "a".
const rar4 = '526172211a0700cf907300000d0000000000000085b37400802100030000000300000002c24124350000000014300100200000006161626304b07b00000700'
const rar5 = '526172211a070100c51a3332030100007d8a9463100202030403808302c24124350001016161626319b23a3503050000'

function rar(hex: string) {
  return new File([Uint8Array.from(hex.match(/../g)!, byte => parseInt(byte, 16))], 'logs.rar')
}

describe('log attachment preflight', () => {
  it.each([true, false])('reads the entire ZIP directory, including entries after metadata (zip64=%s)', async zip64 => {
    expect(await inspectLogAttachment(await zip(zip64))).toEqual({ bytes: 7, metadata: true })
  })
  it.each([rar4, rar5])('reads a stored RAR directory', async hex => {
    expect(await inspectLogAttachment(rar(hex))).toEqual({ bytes: 3, metadata: null })
  })
  it('warns about volumes, without rejecting the upload', async () => {
    expect(await inspectLogAttachment(rar(rar4.replace('cf90730000', 'f1fb730100'))))
      .toEqual({ bytes: null, metadata: null, rarIssue: 'volume' })
  })
  it('defers truncated and unreadable directories to the server', async () => {
    for (const file of [rar(rar5.slice(0, -8)), new File(['not a zip'], 'old.zip')]) {
      expect(await inspectLogAttachment(file)).toEqual({ bytes: null, metadata: null })
    }
  })
  it('counts copied spreadsheets at their file size and retains the exact limit boundary', async () => {
    const archive = await zip(false)
    const sheet = new File([archive], 'logs.xlsx')
    const results = await Promise.all([archive, sheet, new File(['binary'], 'logs.7z')].map(inspectLogAttachment))
    expect(results[1].bytes).toBe(sheet.size)
    expect(exceedsExtractLimit(results, sheet.size + 7)).toBe(false)
    expect(exceedsExtractLimit(results, sheet.size + 6)).toBe(true)
    expect(exceedsExtractLimit(results, null)).toBe(false)
  })
})
