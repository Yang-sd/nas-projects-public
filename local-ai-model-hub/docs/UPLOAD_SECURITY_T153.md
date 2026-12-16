# T-153 upload security

`validate_upload()` runs before storage: relative-key traversal checks, byte
limits, executable magic blocking, MIME/signature validation and bounded ZIP
inspection. ZIP entries cannot contain absolute or `..` paths, encrypted files
are rejected, entry count and total uncompressed bytes are capped, and extreme
compression ratios are blocked to prevent decompression bombs.

The function returns only safe relative metadata and never writes the upload;
callers must persist bytes only after it succeeds.
