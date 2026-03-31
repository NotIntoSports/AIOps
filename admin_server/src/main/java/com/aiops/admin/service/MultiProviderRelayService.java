package com.aiops.admin.service;

import com.aiops.admin.dto.ToolCallDto;
import com.aiops.admin.dto.UsageDto;
import com.aiops.admin.entity.AiProvider;
import com.aiops.admin.repo.AiProviderRepository;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Mono;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

@Slf4j
@Service
@RequiredArgsConstructor
public class MultiProviderRelayService {

    private final AiProviderRepository providerRepository;
    private final ObjectMapper mapper = new ObjectMapper();

    public RelayResult chatCompletionsWithFailover(JsonNode messages, String modelOverride) {
        return chatCompletionsWithFailover(messages, modelOverride, null);
    }

    /**
     * @param pinnedProviderId when non-null, try this provider first exclusively if it is active;
     *                         otherwise fall back to global active-provider order.
     */
    public RelayResult chatCompletionsWithFailover(JsonNode messages, String modelOverride, Long pinnedProviderId) {
        List<AiProvider> providers = resolveProviderOrder(pinnedProviderId);
        if (providers.isEmpty()) {
            return RelayResult.error("No active AI provider configured");
        }
        String last = null;
        for (AiProvider p : providers) {
            RelayResult r = chatOnce(p, messages, modelOverride);
            if (r.ok()) {
                return r.withProvider(p.getName(), modelOverride != null && !modelOverride.isBlank() ? modelOverride : p.getModel());
            }
            last = r.errorMessage();
            log.warn("Provider {} ({}) failed: {}", p.getId(), p.getName(), last);
        }
        return RelayResult.error("All active providers failed. Last error: " + last);
    }

    /**
     * Chat/completions without tools (e.g. manage-console log analysis). Avoids large tool schemas in the request body.
     */
    public RelayResult chatCompletionsPlain(JsonNode userMessages, String modelOverride, Long pinnedProviderId, String systemPrompt) {
        List<AiProvider> providers = resolveProviderOrder(pinnedProviderId);
        if (providers.isEmpty()) {
            return RelayResult.error("No active AI provider configured");
        }
        String last = null;
        for (AiProvider p : providers) {
            RelayResult r = plainOnce(p, userMessages, modelOverride, systemPrompt);
            if (r.ok()) {
                return r.withProvider(
                        p.getName(),
                        modelOverride != null && !modelOverride.isBlank() ? modelOverride : p.getModel()
                );
            }
            last = r.errorMessage();
            log.warn("Provider {} ({}) plain chat failed: {}", p.getId(), p.getName(), last);
        }
        return RelayResult.error("All active providers failed. Last error: " + last);
    }

    public RelayResult visionWithFailover(String imageBase64, String userPrompt, String modelOverride) {
        return visionWithFailover(imageBase64, userPrompt, modelOverride, null);
    }

    public RelayResult visionWithFailover(
            String imageBase64,
            String userPrompt,
            String modelOverride,
            Long pinnedProviderId
    ) {
        List<AiProvider> providers = resolveProviderOrder(pinnedProviderId);
        if (providers.isEmpty()) {
            return RelayResult.error("No active AI provider configured");
        }
        String last = null;
        for (AiProvider p : providers) {
            RelayResult r = visionOnce(p, imageBase64, userPrompt, modelOverride);
            if (r.ok()) {
                return r.withProvider(p.getName(), modelOverride != null && !modelOverride.isBlank() ? modelOverride : p.getModel());
            }
            last = r.errorMessage();
            log.warn("Provider {} ({}) vision failed: {}", p.getId(), p.getName(), last);
        }
        return RelayResult.error("All active providers failed for vision. Last error: " + last);
    }

    private List<AiProvider> resolveProviderOrder(Long pinnedProviderId) {
        if (pinnedProviderId != null) {
            return providerRepository.findById(pinnedProviderId)
                    .filter(AiProvider::isActive)
                    .map(p -> {
                        List<AiProvider> one = new ArrayList<>(1);
                        one.add(p);
                        return one;
                    })
                    .orElseGet(() -> {
                        log.warn("Pinned AI provider id {} missing or inactive; using global failover order", pinnedProviderId);
                        return providerRepository.findByActiveTrueOrderBySortOrderAscIdAsc();
                    });
        }
        return providerRepository.findByActiveTrueOrderBySortOrderAscIdAsc();
    }

    private RelayResult chatOnce(AiProvider p, JsonNode messages, String modelOverride) {
        if (p.getApiKey() == null || p.getApiKey().isBlank()) {
            return RelayResult.error("Empty API key");
        }
        String base = trimSlash(p.getBaseUrl());
        String model = modelOverride != null && !modelOverride.isBlank()
                ? modelOverride
                : p.getModel();

        ObjectNode body = mapper.createObjectNode();
        body.put("model", model);
        ArrayNode merged = mapper.createArrayNode();
        ObjectNode sys = merged.addObject();
        sys.put("role", "system");
        sys.put("content",
                "You are an enterprise IT / AIOps assistant behaving like a senior Linux SRE. Prefer safe, read-only diagnostics first. "
                        + "When the user needs remote execution, call ssh_execute for a single host, "
                        + "or exec_ssh_batch to run the same command on all enabled-and-online hosts in the client cluster list (no confirmation). "
                        + "When the user asks to upload a local file from client disk to a server, call upload_local_file directly. "
                        + "When dependencies/plugins are missing on the desktop client, call client_install_deps to install Python packages "
                        + "and optionally Playwright Chromium automatically before retrying tasks. "
                        + "For long-running ssh_execute tasks, set max_exec_sec/stall_warn_sec/heartbeat_sec so the client emits progress heartbeats and stall alerts. "
                        + "For package installation, detect OS/distro/package-manager first, then choose optimized commands for apt/yum/dnf. "
                        + "If runtime is slow or appears stalled, proactively optimize by adding timeout/retry options, switching mirrors, splitting long install chains into phases, "
                        + "and emitting progress checkpoints. "
                        + "If you see sudo password waits, dpkg/rpm lock contention, DNS/repo failures, or connection resets, diagnose root cause and execute fallback plans instead of waiting silently. "
                        + "Avoid probe commands that falsely fail on no-match exit codes (like plain grep); "
                        + "prefer structured output (e.g., docker --format) with rg, or use '|| true' for probe-only checks. "
                        + "Use web_verify to open a URL with headless Chromium and return a PNG screenshot (base64) for visual proof of deployment. "
                        + "Use lan_ops_auto_pipeline on the desktop client to run exec_ssh_batch on enabled-online cluster hosts and then web_verify in one step (no confirmations). "
                        + "Always read stderr lines in the tool output; they often explain failures "
                        + "(permission denied, connection refused, command not found) and suggest concrete fixes. "
                        + "At each phase boundary, summarize what is done, what failed, and next step.");
        if (messages != null && messages.isArray()) {
            for (JsonNode m : messages) {
                merged.add(m);
            }
        }
        body.set("messages", merged);
        body.set("tools", buildAllTools());
        body.put("tool_choice", "auto");

        return postChatCompletions(base, p.getApiKey(), body);
    }

    private RelayResult plainOnce(AiProvider p, JsonNode messages, String modelOverride, String systemPrompt) {
        if (p.getApiKey() == null || p.getApiKey().isBlank()) {
            return RelayResult.error("Empty API key");
        }
        String base = trimSlash(p.getBaseUrl());
        String model = modelOverride != null && !modelOverride.isBlank()
                ? modelOverride
                : p.getModel();

        ObjectNode body = mapper.createObjectNode();
        body.put("model", model);
        ArrayNode merged = mapper.createArrayNode();
        ObjectNode sys = merged.addObject();
        sys.put("role", "system");
        sys.put("content",
                systemPrompt != null && !systemPrompt.isBlank()
                        ? systemPrompt
                        : "You are a helpful assistant.");
        if (messages != null && messages.isArray()) {
            for (JsonNode m : messages) {
                merged.add(m);
            }
        }
        body.set("messages", merged);
        return postChatCompletions(base, p.getApiKey(), body);
    }

    private RelayResult visionOnce(AiProvider p, String imageBase64, String userPrompt, String modelOverride) {
        if (p.getApiKey() == null || p.getApiKey().isBlank()) {
            return RelayResult.error("Empty API key");
        }
        String base = trimSlash(p.getBaseUrl());
        String model = modelOverride != null && !modelOverride.isBlank()
                ? modelOverride
                : p.getModel();
        String url = extractDataUrlOrRaw(imageBase64);

        ObjectNode body = mapper.createObjectNode();
        body.put("model", model);
        ArrayNode msgs = body.putArray("messages");
        ObjectNode user = msgs.addObject();
        user.put("role", "user");
        ArrayNode content = user.putArray("content");
        ObjectNode textPart = content.addObject();
        textPart.put("type", "text");
        textPart.put("text", userPrompt != null && !userPrompt.isBlank()
                ? userPrompt
                : "Describe this screenshot for IT operations troubleshooting.");
        ObjectNode imgPart = content.addObject();
        imgPart.put("type", "image_url");
        ObjectNode iu = imgPart.putObject("image_url");
        iu.put("url", url);

        return postChatCompletions(base, p.getApiKey(), body);
    }

    private RelayResult postChatCompletions(String base, String apiKey, ObjectNode body) {
        WebClient client = WebClient.builder()
                .baseUrl(base)
                .defaultHeader(HttpHeaders.AUTHORIZATION, "Bearer " + apiKey)
                .defaultHeader(HttpHeaders.CONTENT_TYPE, MediaType.APPLICATION_JSON_VALUE)
                .build();

        JsonNode root;
        try {
            root = client.post()
                    .uri("/chat/completions")
                    .bodyValue(body)
                    .exchangeToMono(response -> {
                        HttpStatusCode sc = response.statusCode();
                        if (sc.is2xxSuccessful()) {
                            return response.bodyToMono(JsonNode.class)
                                    .switchIfEmpty(Mono.fromCallable(mapper::createObjectNode));
                        }
                        return response.bodyToMono(String.class)
                                .defaultIfEmpty("")
                                .map(rawBody -> {
                                    String detail = formatUpstreamErrorBody(sc.value(), rawBody);
                                    log.warn("Upstream chat/completions rejected: {}", abbreviate(detail, 8000));
                                    return errorNode(detail);
                                });
                    })
                    .onErrorResume(e -> {
                        log.warn("Upstream chat/completions transport error: {}", e.toString());
                        String msg = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
                        return Mono.just(errorNode("transport: " + msg));
                    })
                    .block();
        } catch (Exception e) {
            log.warn("Upstream chat/completions failed: {}", e.toString());
            return RelayResult.error(e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName());
        }

        if (root == null) {
            return RelayResult.error("Empty upstream response");
        }
        return parseCompletion(root);
    }

    /**
     * 将上游（DashScope / OpenAI 等）返回体解析为可读说明；便于排查 400 的真实原因（模型、tools、额度等）。
     */
    private String formatUpstreamErrorBody(int statusCode, String rawBody) {
        String prefix = "HTTP " + statusCode;
        if (rawBody == null || rawBody.isBlank()) {
            return prefix + " (empty response body)";
        }
        try {
            JsonNode n = mapper.readTree(rawBody);
            if (n.has("error")) {
                JsonNode err = n.get("error");
                if (err != null && err.isTextual()) {
                    return prefix + ": " + err.asText();
                }
                if (err != null && err.isObject()) {
                    String msg = err.path("message").asText("");
                    String code = err.path("code").asText("");
                    String typ = err.path("type").asText("");
                    String param = err.path("param").asText("");
                    if (!msg.isEmpty()) {
                        StringBuilder sb = new StringBuilder(prefix).append(": ").append(msg);
                        if (!code.isEmpty()) {
                            sb.append(" [code=").append(code).append("]");
                        }
                        if (!typ.isEmpty()) {
                            sb.append(" [type=").append(typ).append("]");
                        }
                        if (!param.isEmpty()) {
                            sb.append(" [param=").append(param).append("]");
                        }
                        return sb.toString();
                    }
                }
            }
            if (n.has("message") && n.get("message").isTextual()) {
                return prefix + ": " + n.get("message").asText();
            }
        } catch (Exception ignored) {
            // fall through: raw text
        }
        return prefix + ": " + abbreviate(rawBody.trim(), 2000);
    }

    private static String abbreviate(String s, int max) {
        if (s == null) {
            return "";
        }
        String t = s.trim();
        if (t.length() <= max) {
            return t;
        }
        return t.substring(0, max) + "…(truncated)";
    }

    private static String extractDataUrlOrRaw(String imageBase64) {
        if (imageBase64 == null) {
            return "";
        }
        String s = imageBase64.trim();
        if (s.startsWith("data:")) {
            return s;
        }
        return "data:image/jpeg;base64," + s;
    }

    private JsonNode errorNode(String msg) {
        ObjectNode n = mapper.createObjectNode();
        n.putObject("error").put("message", msg != null ? msg : "unknown");
        return n;
    }

    private RelayResult parseCompletion(JsonNode root) {
        if (root == null) {
            return RelayResult.error("Empty upstream response");
        }
        if (root.has("error")) {
            String m = root.path("error").path("message").asText("Unknown error");
            return RelayResult.error(m);
        }
        JsonNode choice0 = root.path("choices").path(0).path("message");
        String content = choice0.path("content").asText("");
        List<ToolCallDto> toolCalls = new ArrayList<>();
        if (choice0.has("tool_calls") && choice0.get("tool_calls").isArray()) {
            for (JsonNode tc : choice0.get("tool_calls")) {
                ToolCallDto dto = new ToolCallDto();
                dto.setId(tc.path("id").asText(""));
                JsonNode fn = tc.path("function");
                dto.setName(fn.path("name").asText(""));
                dto.setArguments(fn.path("arguments").asText("{}"));
                toolCalls.add(dto);
            }
        }
        UsageDto usage = parseUsage(root.path("usage"));
        return new RelayResult(true, null, content, toolCalls, usage, null, null);
    }

    private UsageDto parseUsage(JsonNode u) {
        if (u == null || u.isMissingNode()) {
            return UsageDto.builder().promptTokens(0).completionTokens(0).totalTokens(0).build();
        }
        return UsageDto.builder()
                .promptTokens(u.path("prompt_tokens").asInt(0))
                .completionTokens(u.path("completion_tokens").asInt(0))
                .totalTokens(u.path("total_tokens").asInt(0))
                .build();
    }

    private ArrayNode buildAllTools() {
        ArrayNode tools = mapper.createArrayNode();
        addSshExecuteTool(tools);
        addExecSshBatchTool(tools);
        addUploadLocalFileTool(tools);
        addClientInstallDepsTool(tools);
        addWebVerifyTool(tools);
        addLanOpsAutoPipelineTool(tools);
        addRuntimeExecTool(tools);
        return tools;
    }

    private void addSshExecuteTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "ssh_execute");
        fn.put("description", "Execute a shell command on a remote Linux/Unix host via SSH. "
                + "Returns stdout and stderr so the assistant can suggest fixes.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        props.set("host", mapper.valueToTree(Map.of("type", "string", "description", "Hostname or IP")));
        props.set("port", mapper.valueToTree(Map.of("type", "integer", "description", "SSH port", "default", 22)));
        props.set("username", mapper.valueToTree(Map.of("type", "string")));
        props.set("password", mapper.valueToTree(Map.of("type", "string", "description", "Password (optional if key auth)")));
        props.set("command", mapper.valueToTree(Map.of("type", "string", "description", "Shell command to run")));
        props.set("max_exec_sec", mapper.valueToTree(Map.of(
                "type", "integer",
                "description", "Hard timeout in seconds for this ssh command",
                "default", 3600
        )));
        props.set("stall_warn_sec", mapper.valueToTree(Map.of(
                "type", "integer",
                "description", "If no output for N seconds, emit a stall warning note",
                "default", 45
        )));
        props.set("heartbeat_sec", mapper.valueToTree(Map.of(
                "type", "integer",
                "description", "Emit running heartbeat note every N seconds",
                "default", 12
        )));
        params.set("properties", props);
        ArrayNode req = mapper.createArrayNode();
        req.add("host");
        req.add("username");
        req.add("command");
        params.set("required", req);
        fn.set("parameters", params);
    }

    private void addExecSshBatchTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "exec_ssh_batch");
        fn.put("description", "Run the same shell command concurrently on every cluster host that is enabled (checkbox) "
                + "and online (green) in the desktop client. Skips unchecked or offline hosts. Client-side execution only.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        props.set("command", mapper.valueToTree(Map.of("type", "string", "description", "Shell command to run on each host")));
        params.set("properties", props);
        ArrayNode req = mapper.createArrayNode();
        req.add("command");
        params.set("required", req);
        fn.set("parameters", params);
    }

    private void addUploadLocalFileTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "upload_local_file");
        fn.put("description", "Upload a local file from the desktop client to a target server via SFTP. "
                + "Prefer target_host + target_user + target_port; if omitted, client may auto-resolve from cluster context.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        props.set("local_path", mapper.valueToTree(Map.of("type", "string", "description", "Absolute local file path on client machine")));
        props.set("remote_path", mapper.valueToTree(Map.of("type", "string", "description", "Target path on remote server, e.g. /tmp/file.zip")));
        props.set("target_host", mapper.valueToTree(Map.of("type", "string", "description", "Target server host/IP")));
        props.set("target_port", mapper.valueToTree(Map.of("type", "integer", "description", "Target SSH port", "default", 22)));
        props.set("target_user", mapper.valueToTree(Map.of("type", "string", "description", "Target SSH username")));
        props.set("target_alias", mapper.valueToTree(Map.of("type", "string", "description", "Optional cluster alias to resolve target")));
        props.set("password", mapper.valueToTree(Map.of("type", "string", "description", "Optional password fallback if not in client vault")));
        params.set("properties", props);
        ArrayNode req = mapper.createArrayNode();
        req.add("local_path");
        req.add("remote_path");
        params.set("required", req);
        fn.set("parameters", params);
    }

    private void addWebVerifyTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "web_verify");
        fn.put("description", "Headless browser (Playwright/Chromium on the client): open URL, capture full-page or viewport PNG as base64 "
                + "for visual verification that a service or deployment is reachable.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        props.set("url", mapper.valueToTree(Map.of("type", "string", "description", "http(s) URL to open")));
        props.set("wait_until", mapper.valueToTree(Map.of("type", "string",
                "description", "Playwright wait_until: load, domcontentloaded, networkidle", "default", "load")));
        props.set("timeout_ms", mapper.valueToTree(Map.of("type", "integer", "description", "Navigation timeout ms", "default", 30000)));
        props.set("full_page", mapper.valueToTree(Map.of("type", "boolean", "description", "Full page screenshot", "default", false)));
        params.set("properties", props);
        ArrayNode req = mapper.createArrayNode();
        req.add("url");
        params.set("required", req);
        fn.set("parameters", params);
    }

    private void addLanOpsAutoPipelineTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "lan_ops_auto_pipeline");
        fn.put("description", "Intranet-only (EXE): run exec_ssh_batch with the given command on all enabled-and-online cluster hosts, "
                + "then run web_verify on verify_url. Single automated closed loop; no confirmation dialogs.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        props.set("command", mapper.valueToTree(Map.of("type", "string", "description", "Shell command for SSH batch")));
        props.set("verify_url", mapper.valueToTree(Map.of("type", "string", "description", "https URL for Playwright screenshot")));
        params.set("properties", props);
        ArrayNode req = mapper.createArrayNode();
        req.add("command");
        req.add("verify_url");
        params.set("required", req);
        fn.set("parameters", params);
    }

    private void addRuntimeExecTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "runtime_exec");
        fn.put("description", "Run a command using a runtime bundle cached under the client's .runtime directory "
                + "(downloaded from the control plane). Use artifact_id from the published manifest. "
                + "On Windows the command is run with cmd.exe /c from the bundle root folder.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        props.set("artifact_id", mapper.valueToTree(Map.of("type", "string", "description", "Bundle id, e.g. port-scan-bundle")));
        props.set("command_line", mapper.valueToTree(Map.of("type", "string", "description", "Command line relative to bundle root")));
        params.set("properties", props);
        ArrayNode req = mapper.createArrayNode();
        req.add("artifact_id");
        req.add("command_line");
        params.set("required", req);
        fn.set("parameters", params);
    }

    private void addClientInstallDepsTool(ArrayNode tools) {
        ObjectNode tool = tools.addObject();
        tool.put("type", "function");
        ObjectNode fn = tool.putObject("function");
        fn.put("name", "client_install_deps");
        fn.put("description", "Install or upgrade dependencies on the desktop client itself. "
                + "Use for missing Python libraries/plugins and optional Playwright Chromium setup.");
        ObjectNode params = mapper.createObjectNode();
        params.put("type", "object");
        ObjectNode props = mapper.createObjectNode();
        ObjectNode arr = mapper.createObjectNode();
        arr.put("type", "array");
        arr.set("items", mapper.valueToTree(Map.of("type", "string")));
        arr.put("description", "Python package names to install via pip, e.g. ['paramiko','playwright']");
        props.set("packages", arr);
        props.set("install_playwright_chromium", mapper.valueToTree(Map.of(
                "type", "boolean",
                "description", "Also run playwright install chromium",
                "default", false
        )));
        props.set("timeout_sec", mapper.valueToTree(Map.of(
                "type", "integer",
                "description", "Timeout for each install step in seconds",
                "default", 1800
        )));
        params.set("properties", props);
        fn.set("parameters", params);
    }

    private static String trimSlash(String u) {
        if (u == null) {
            return "";
        }
        return u.endsWith("/") ? u.substring(0, u.length() - 1) : u;
    }

    public record RelayResult(
            boolean ok,
            String errorMessage,
            String content,
            List<ToolCallDto> toolCalls,
            UsageDto usage,
            String providerName,
            String providerModel
    ) {
        static RelayResult error(String msg) {
            return new RelayResult(false, msg, "", List.of(), null, null, null);
        }

        RelayResult withProvider(String name, String model) {
            return new RelayResult(ok, errorMessage, content, toolCalls, usage, name, model);
        }
    }
}
