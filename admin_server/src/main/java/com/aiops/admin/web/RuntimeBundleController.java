package com.aiops.admin.web;

import com.aiops.admin.service.RuntimeBundleService;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;

@RestController
@RequestMapping("/api/sys")
@RequiredArgsConstructor
public class RuntimeBundleController {

    private final RuntimeBundleService runtimeBundleService;

    @GetMapping(value = "/manifest", produces = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<String> manifest() {
        try {
            String json = runtimeBundleService.readManifestJson();
            return ResponseEntity.ok(json);
        } catch (Exception e) {
            return ResponseEntity.internalServerError().body("{\"error\":\"" + escape(e.getMessage()) + "\"}");
        }
    }

    @GetMapping("/download/{artifactId}")
    public ResponseEntity<StreamingResponseBody> download(@PathVariable String artifactId) {
        try {
            var path = runtimeBundleService.resolveArtifactFile(artifactId);
            if (!Files.isRegularFile(path)) {
                return ResponseEntity.notFound().build();
            }
            long len = Files.size(path);
            String name = path.getFileName().toString();

            StreamingResponseBody body = outputStream -> {
                try (InputStream in = Files.newInputStream(path)) {
                    copyLarge(in, outputStream);
                }
            };

            return ResponseEntity.ok()
                    .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"" + name + "\"")
                    .contentType(MediaType.APPLICATION_OCTET_STREAM)
                    .contentLength(len)
                    .body(body);
        } catch (IllegalArgumentException e) {
            return ResponseEntity.notFound().build();
        } catch (Exception e) {
            return ResponseEntity.internalServerError().build();
        }
    }

    private static void copyLarge(InputStream in, OutputStream out) throws java.io.IOException {
        byte[] buf = new byte[256 * 1024];
        int n;
        while ((n = in.read(buf)) >= 0) {
            if (n > 0) {
                out.write(buf, 0, n);
            }
        }
    }

    private static String escape(String s) {
        if (s == null) {
            return "";
        }
        return s.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
