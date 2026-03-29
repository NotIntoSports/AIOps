package com.aiops.admin.service;

import com.aiops.admin.config.AiOpsProperties;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.regex.Pattern;

@Service
@RequiredArgsConstructor
public class RuntimeBundleService {

    private static final Pattern SAFE_ID = Pattern.compile("^[a-zA-Z0-9._-]{1,64}$");

    private final AiOpsProperties properties;
    private final ObjectMapper mapper = new ObjectMapper();

    public Path repoDir() {
        return Path.of(properties.getRuntimeRepoDir()).toAbsolutePath().normalize();
    }

    public Path manifestPath() {
        return repoDir().resolve("manifest.json");
    }

    public String readManifestJson() throws IOException {
        Path p = manifestPath();
        if (!Files.isRegularFile(p)) {
            return "{\"version\":1,\"artifacts\":[]}";
        }
        return Files.readString(p);
    }

    public Path resolveArtifactFile(String artifactId) throws IOException {
        if (artifactId == null || !SAFE_ID.matcher(artifactId).matches()) {
            throw new IllegalArgumentException("Invalid artifact id");
        }
        JsonNode root = mapper.readTree(readManifestJson());
        JsonNode arts = root.path("artifacts");
        if (!arts.isArray()) {
            throw new IllegalStateException("Invalid manifest");
        }
        String fileName = null;
        for (JsonNode a : arts) {
            if (artifactId.equals(a.path("id").asText())) {
                fileName = a.path("fileName").asText(null);
                break;
            }
        }
        if (fileName == null || fileName.isBlank()) {
            throw new IllegalArgumentException("Unknown artifact id");
        }
        if (fileName.contains("..") || fileName.startsWith("/") || fileName.startsWith("\\")) {
            throw new IllegalArgumentException("Invalid file name");
        }
        Path f = repoDir().resolve(fileName).normalize();
        if (!f.startsWith(repoDir())) {
            throw new IllegalArgumentException("Path traversal");
        }
        return f;
    }
}
