/**
 * Small text helpers shared by the client modules.
 */

/** UTF-8 byte length - the server enforces size limits in bytes, not chars. */
export function utf8ByteLength(text) {
    if (typeof TextEncoder !== 'undefined') {
        return new TextEncoder().encode(text).length;
    }
    return text.length;
}
