package com.aiops.admin.web;

import com.aiops.admin.config.AiOpsProperties;
import com.aiops.admin.config.PublicBaseUrlService;
import com.aiops.admin.dto.AnalyzeLogsRequest;
import com.aiops.admin.entity.AdminErrorLog;
import com.aiops.admin.entity.AiProvider;
import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.entity.ModelUsageStat;
import com.aiops.admin.repo.AiProviderRepository;
import com.aiops.admin.repo.AuthCodeRepository;
import com.aiops.admin.repo.ModelUsageStatRepository;
import com.aiops.admin.service.AdminErrorLogService;
import com.aiops.admin.service.AuthCodeService;
import com.aiops.admin.service.ManageLoginAttemptService;
import com.aiops.admin.service.ManageLogAnalysisService;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;

import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@Controller
@RequiredArgsConstructor
public class ManageConsoleController {

    private static final long ONLINE_SECONDS = 90L;
    private static final int AUTO_REFRESH_SECONDS = 5;
    private static final int AUTO_REFRESH_MS = AUTO_REFRESH_SECONDS * 1000;
    private static final DateTimeFormatter HEARTBEAT_FMT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.systemDefault());

    private final AuthCodeRepository authCodeRepository;
    private final AiProviderRepository aiProviderRepository;
    private final ModelUsageStatRepository modelUsageStatRepository;
    private final AuthCodeService authCodeService;
    private final AdminErrorLogService adminErrorLogService;
    private final ManageLogAnalysisService manageLogAnalysisService;
    private final ManageLoginAttemptService manageLoginAttemptService;
    private final AiOpsProperties aiOpsProperties;
    private final PublicBaseUrlService publicBaseUrlService;
    private static final int USAGE_PAGE_SIZE = 4;

    @GetMapping("/manage/login")
    public String loginPage() {
        return "manage/login";
    }

    @PostMapping("/manage/login")
    public String login(
            @RequestParam("username") String username,
            @RequestParam("password") String password,
            jakarta.servlet.http.HttpServletRequest request,
            jakarta.servlet.http.HttpSession session
    ) {
        String source = loginSourceKey(request);
        if (manageLoginAttemptService.isLocked(source)) {
            return "redirect:/manage/login?error=1&locked=1";
        }
        var m = aiOpsProperties.getManage();
        String cu = m.getUsername() != null ? m.getUsername().trim() : "";
        String cp = m.getPassword() != null ? m.getPassword() : "";
        if (!cp.isBlank() && cu.equals(username != null ? username.trim() : "") && cp.equals(password != null ? password : "")) {
            manageLoginAttemptService.recordSuccess(source);
            session.setAttribute("MANAGE_AUTH", Boolean.TRUE);
            session.setAttribute("MANAGE_USER", cu);
            return "redirect:/manage";
        }
        manageLoginAttemptService.recordFailure(source);
        return "redirect:/manage/login?error=1";
    }

    @PostMapping("/manage/change-password")
    public String changePassword(
            @RequestParam("currentPassword") String currentPassword,
            @RequestParam("newPassword") String newPassword,
            @RequestParam("confirmPassword") String confirmPassword,
            jakarta.servlet.http.HttpSession session,
            RedirectAttributes ra
    ) {
        if (!Boolean.TRUE.equals(session.getAttribute("MANAGE_AUTH"))) {
            return "redirect:/manage/login";
        }
        var m = aiOpsProperties.getManage();
        String cp = m.getPassword() != null ? m.getPassword() : "";
        if (cp.isBlank()) {
            ra.addFlashAttribute("pwdMsgKey", "manage.pwd.disabled");
            return "redirect:/manage";
        }
        if (!cp.equals(currentPassword != null ? currentPassword : "")) {
            ra.addFlashAttribute("pwdMsgKey", "manage.pwd.current_bad");
            return "redirect:/manage";
        }
        String np = newPassword != null ? newPassword.trim() : "";
        if (np.length() < 6) {
            ra.addFlashAttribute("pwdMsgKey", "manage.pwd.too_short");
            return "redirect:/manage";
        }
        if (!np.equals(confirmPassword != null ? confirmPassword.trim() : "")) {
            ra.addFlashAttribute("pwdMsgKey", "manage.pwd.not_match");
            return "redirect:/manage";
        }
        m.setPassword(np);
        ra.addFlashAttribute("pwdMsgKey", "manage.pwd.changed");
        return "redirect:/manage";
    }

    @GetMapping("/manage")
    public String dashboard(jakarta.servlet.http.HttpSession session, Model model) {
        List<AuthCode> codes = authCodeRepository.findAllByOrderByIdDesc();
        Instant now = Instant.now();
        model.addAttribute("codes", codes);
        model.addAttribute("authPacks", buildAuthPackMap(codes));
        model.addAttribute("now", now);
        model.addAttribute("onlineSeconds", ONLINE_SECONDS);
        model.addAttribute("autoRefreshSeconds", AUTO_REFRESH_SECONDS);
        model.addAttribute("autoRefreshMs", AUTO_REFRESH_MS);
        model.addAttribute("publicBaseUrl", publicBaseUrlService.effectiveBaseUrl());
        model.addAttribute("defaultValidityHours", aiOpsProperties.getAuthCode().getDefaultValidityHours());
        model.addAttribute("maxValidityHours", aiOpsProperties.getAuthCode().getMaxValidityHours());
        UsagePage up = usagePage(0, USAGE_PAGE_SIZE);
        model.addAttribute("usageRows", up.rows);
        model.addAttribute("usageTotalTokens", up.totalTokens);
        model.addAttribute("usagePage", up.page);
        model.addAttribute("usageSize", up.size);
        model.addAttribute("usageTotalPages", up.totalPages);
        Object mu = session.getAttribute("MANAGE_USER");
        model.addAttribute("manageUser", mu == null ? "" : String.valueOf(mu));
        model.addAttribute("activeNav", "codes");
        return "manage/index";
    }

    /** Active providers for auth-code pinned-route dropdown (JSON). */
    @GetMapping("/manage/provider-options")
    @ResponseBody
    public List<Map<String, Object>> providerOptionsApi() {
        List<Map<String, Object>> providerOptions = new ArrayList<>();
        for (AiProvider p : aiProviderRepository.findByActiveTrueOrderBySortOrderAscIdAsc()) {
            Map<String, Object> o = new LinkedHashMap<>();
            o.put("id", p.getId());
            o.put("name", p.getName());
            o.put("model", p.getModel());
            providerOptions.add(o);
        }
        return providerOptions;
    }

    @GetMapping("/manage/logs")
    public String logsPage(jakarta.servlet.http.HttpSession session, Model model) {
        Object mu = session.getAttribute("MANAGE_USER");
        model.addAttribute("manageUser", mu == null ? "" : String.valueOf(mu));
        model.addAttribute("activeNav", "logs");
        String lid = aiOpsProperties.getManage().getLogAnalysisLicenseId();
        model.addAttribute("logAnalysisLicenseConfigured", lid != null && !lid.isBlank());
        return "manage/logs";
    }

    @GetMapping("/manage/logs/api")
    @ResponseBody
    public Map<String, Object> logsApi(
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "25") int size,
            @RequestParam(required = false) String license,
            @RequestParam(required = false) String level
    ) {
        int s = Math.max(1, Math.min(100, size));
        int p = Math.max(0, page);
        Page<AdminErrorLog> pg = adminErrorLogService.search(license, level, PageRequest.of(p, s));
        List<Map<String, Object>> rows = new ArrayList<>();
        for (AdminErrorLog e : pg.getContent()) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("id", e.getId());
            m.put("createdAt", e.getCreatedAt() != null ? HEARTBEAT_FMT.format(e.getCreatedAt()) : "");
            m.put("level", e.getLevel());
            m.put("category", e.getCategory());
            m.put("licenseId", e.getLicenseId() != null ? e.getLicenseId() : "");
            m.put("message", e.getMessage());
            m.put("detail", e.getDetail() != null ? e.getDetail() : "");
            rows.add(m);
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("rows", rows);
        out.put("page", pg.getNumber());
        out.put("size", pg.getSize());
        out.put("totalPages", pg.getTotalPages());
        out.put("totalElements", pg.getTotalElements());
        return out;
    }

    /** AI analysis for current log filters (tokens billed to aiops.manage.log-analysis-license-id). */
    @PostMapping("/manage/logs/analyze")
    @ResponseBody
    public Map<String, Object> analyzeLogs(@RequestBody(required = false) AnalyzeLogsRequest body) {
        AnalyzeLogsRequest req = body != null ? body : new AnalyzeLogsRequest();
        return manageLogAnalysisService.analyze(req);
    }

    @GetMapping("/manage/usage-models")
    @ResponseBody
    public Map<String, Object> usageModels(
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "4") int size
    ) {
        UsagePage up = usagePage(page, size);
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("rows", up.rows);
        m.put("totalTokens", up.totalTokens);
        m.put("page", up.page);
        m.put("size", up.size);
        m.put("totalPages", up.totalPages);
        return m;
    }

    @GetMapping("/manage/auth-codes/live")
    @ResponseBody
    public Map<String, Object> liveAuthCodes() {
        List<AuthCode> codes = authCodeRepository.findAllByOrderByIdDesc();
        Instant now = Instant.now();
        List<Map<String, Object>> rows = new ArrayList<>(codes.size());
        for (AuthCode code : codes) {
            rows.add(toLiveRow(code, now));
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("rows", rows);
        result.put("serverNow", now.toString());
        return result;
    }

    @PostMapping("/manage/auth-codes/generate")
    public String generateAuthCode(
            @RequestParam long totalQuota,
            @RequestParam(required = false) Integer validityHours,
            RedirectAttributes ra
    ) {
        int def = aiOpsProperties.getAuthCode().getDefaultValidityHours();
        int max = aiOpsProperties.getAuthCode().getMaxValidityHours();
        int hours = validityHours != null ? validityHours : def;
        hours = Math.min(Math.max(1, hours), Math.max(1, max));
        // Keep the latest chosen validity as the new default for subsequent generations.
        aiOpsProperties.getAuthCode().setDefaultValidityHours(hours);
        String pack = authCodeService.generateEncodedAuthPack(totalQuota, hours);
        ra.addFlashAttribute("generatedPack", pack);
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/default-validity")
    public String setDefaultValidity(
            @RequestParam("value") Integer value,
            @RequestParam("unit") String unit
    ) {
        int v = value != null ? value : 0;
        if (v <= 0) {
            return "redirect:/manage";
        }
        int maxH = Math.max(1, aiOpsProperties.getAuthCode().getMaxValidityHours());
        int hours;
        String u = unit != null ? unit.trim().toLowerCase() : "hours";
        if ("days".equals(u)) {
            hours = v * 24;
        } else {
            // >24h must use day unit.
            hours = Math.min(v, 24);
        }
        hours = Math.min(Math.max(1, hours), Math.min(maxH, 24 * 7));
        aiOpsProperties.getAuthCode().setDefaultValidityHours(hours);
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/{id}/pinned-provider")
    @ResponseBody
    public Map<String, Object> setPinnedAiProvider(
            @PathVariable Long id,
            @RequestParam(required = false) Long providerId
    ) {
        Map<String, Object> out = new LinkedHashMap<>();
        var optAc = authCodeRepository.findById(id);
        if (optAc.isEmpty()) {
            out.put("ok", false);
            out.put("error", "auth_code_not_found");
            return out;
        }
        AuthCode ac = optAc.get();
        if (providerId == null) {
            ac.setPinnedAiProviderId(null);
            authCodeRepository.save(ac);
            out.put("ok", true);
            out.put("pinnedProviderId", null);
            out.put("pinnedProviderName", null);
            return out;
        }
        var optP = aiProviderRepository.findById(providerId);
        if (optP.isEmpty()) {
            out.put("ok", false);
            out.put("error", "provider_not_found");
            return out;
        }
        ac.setPinnedAiProviderId(optP.get().getId());
        authCodeRepository.save(ac);
        out.put("ok", true);
        out.put("pinnedProviderId", optP.get().getId());
        out.put("pinnedProviderName", optP.get().getName());
        return out;
    }

    @PostMapping("/manage/auth-codes/{id}/revoke")
    public String revoke(@PathVariable Long id) {
        authCodeRepository.findById(id).ifPresent(ac -> {
            ac.setStatus("REVOKED");
            authCodeRepository.save(ac);
        });
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/{id}/reset-usage")
    public String resetUsage(@PathVariable Long id) {
        authCodeRepository.findById(id).ifPresent(ac -> {
            ac.setUsedTokens(0);
            authCodeRepository.save(ac);
        });
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/{id}/enable")
    public String enable(@PathVariable Long id) {
        authCodeRepository.findById(id).ifPresent(ac -> {
            // Enable only clears REVOKED; QUOTA_EXHAUSTED is derived from remaining tokens.
            if ("REVOKED".equalsIgnoreCase(ac.getStatus())) {
                ac.setStatus("ACTIVE");
                if (authCodeService.isQuotaExhausted(ac)) {
                    ac.setStatus("QUOTA_EXHAUSTED");
                }
                authCodeRepository.save(ac);
            }
        });
        return "redirect:/manage";
    }

    @PostMapping("/manage/auth-codes/extend")
    public String extend(
            @RequestParam("id") Long id,
            @RequestParam(required = false) Integer addHours,
            @RequestParam(required = false) Integer addDays,
            @RequestParam(required = false) Long addTokens
    ) {
        authCodeRepository.findById(id).ifPresent(ac -> {
            int h = addHours != null ? addHours : 0;
            int d = addDays != null ? addDays : 0;
            long t = addTokens != null ? addTokens : 0;

            if (h < 0) h = 0;
            if (d < 0) d = 0;
            if (t < 0) t = 0;

            // If both are provided, prefer days (rule: >24h uses day-unit).
            if (d > 0) {
                h = 0;
            } else if (h > 24) {
                d = (h + 23) / 24;
                h = 0;
            }

            if (d > 30) d = 30;
            if (h > 24) h = 24;

            boolean changed = (h > 0) || (d > 0) || (t > 0);
            if (!changed) {
                return;
            }

            if (h > 0) {
                ac.setExpiryDate(ac.getExpiryDate().plus(h, ChronoUnit.HOURS));
            }
            if (d > 0) {
                ac.setExpiryDate(ac.getExpiryDate().plus(d, ChronoUnit.DAYS));
            }
            if (t > 0) {
                ac.setTotalQuota(ac.getTotalQuota() + t);
            }

            // Extension is an admin action: clear REVOKED and re-compute quota status.
            if ("REVOKED".equalsIgnoreCase(ac.getStatus())) {
                ac.setStatus("ACTIVE");
            }
            ac.setStatus(authCodeService.isQuotaExhausted(ac) ? "QUOTA_EXHAUSTED" : "ACTIVE");
            authCodeRepository.save(ac);
        });
        return "redirect:/manage";
    }

    @GetMapping("/manage/providers")
    public String providers(jakarta.servlet.http.HttpSession session, Model model) {
        List<AiProvider> providerList = aiProviderRepository.findAll();
        model.addAttribute("providers", providerList);
        List<Map<String, Object>> rows = new ArrayList<>();
        for (AiProvider p : providerList) {
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("id", p.getId());
            r.put("name", p.getName());
            r.put("model", p.getModel());
            r.put("baseUrl", p.getBaseUrl());
            r.put("sortOrder", p.getSortOrder());
            r.put("active", p.isActive());
            r.put("apiKey", p.getApiKey());
            rows.add(r);
        }
        model.addAttribute("providersRows", rows);
        Object mu = session.getAttribute("MANAGE_USER");
        model.addAttribute("manageUser", mu == null ? "" : String.valueOf(mu));
        model.addAttribute("activeNav", "providers");
        return "manage/providers";
    }

    @PostMapping("/manage/providers")
    public String createProvider(
            @RequestParam String name,
            @RequestParam String model,
            @RequestParam String apiKey,
            @RequestParam String baseUrl,
            @RequestParam(defaultValue = "0") int sortOrder,
            @RequestParam(required = false) String active
    ) {
        boolean on = "true".equalsIgnoreCase(active) || "on".equalsIgnoreCase(active);
        AiProvider p = AiProvider.builder()
                .name(name.trim())
                .model(model.trim())
                .apiKey(apiKey.trim())
                .baseUrl(baseUrl.trim().replaceAll("/+$", ""))
                .sortOrder(sortOrder)
                .active(on)
                .build();
        aiProviderRepository.save(p);
        return "redirect:/manage/providers";
    }

    @PostMapping("/manage/providers/{id}/toggle")
    public String toggleProvider(@PathVariable Long id) {
        aiProviderRepository.findById(id).ifPresent(p -> {
            p.setActive(!p.isActive());
            aiProviderRepository.save(p);
        });
        return "redirect:/manage/providers";
    }

    @PostMapping("/manage/providers/{id}/delete")
    public String deleteProvider(@PathVariable Long id) {
        for (AuthCode ac : authCodeRepository.findAll()) {
            if (id.equals(ac.getPinnedAiProviderId())) {
                ac.setPinnedAiProviderId(null);
                authCodeRepository.save(ac);
            }
        }
        aiProviderRepository.deleteById(id);
        return "redirect:/manage/providers";
    }

    private Map<Long, String> buildAuthPackMap(List<AuthCode> codes) {
        Map<Long, String> authPacks = new LinkedHashMap<>();
        for (AuthCode code : codes) {
            authPacks.put(code.getId(), authCodeService.encodeAuthPack(code.getCode()));
        }
        return authPacks;
    }

    private Map<String, Object> toLiveRow(AuthCode code, Instant now) {
        boolean online = isOnline(code, now);
        long used = code.getUsedTokens();
        long total = code.getTotalQuota();
        double pct = total > 0 ? (100.0 * used / total) : 0.0;
        double width = Math.max(0.0, Math.min(100.0, pct));

        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", code.getId());
        row.put("code", code.getCode());
        row.put("authPack", authCodeService.encodeAuthPack(code.getCode()));
        row.put("status", code.getStatus());
        row.put("online", online);
        row.put("lastComputerName", code.getLastComputerName());
        row.put("lastIp", code.getLastIp());
        row.put("bindMac", code.getBindMac());
        row.put("usedTokens", used);
        row.put("totalQuota", total);
        row.put("usageWidth", width);
        row.put("lastHeartbeatText", code.getLastHeartbeat() != null ? HEARTBEAT_FMT.format(code.getLastHeartbeat()) : null);
        row.put("lastAiProvider", code.getLastAiProvider());
        row.put("lastAiModel", code.getLastAiModel());
        row.put("pinnedProviderId", code.getPinnedAiProviderId());
        String pinName = null;
        if (code.getPinnedAiProviderId() != null) {
            pinName = aiProviderRepository.findById(code.getPinnedAiProviderId())
                    .map(AiProvider::getName)
                    .orElse(null);
        }
        row.put("pinnedProviderName", pinName);
        row.put("lifetimeUsedTokens", code.getLifetimeUsedTokens());
        row.put("createdAtText", code.getCreatedAt() != null ? HEARTBEAT_FMT.format(code.getCreatedAt()) : null);
        return row;
    }

    private static String loginSourceKey(jakarta.servlet.http.HttpServletRequest request) {
        if (request == null) {
            return "unknown";
        }
        String xff = request.getHeader("X-Forwarded-For");
        if (xff != null && !xff.isBlank()) {
            String first = xff.split(",")[0].trim();
            if (!first.isBlank()) {
                return first;
            }
        }
        String remote = request.getRemoteAddr();
        return remote != null && !remote.isBlank() ? remote.trim() : "unknown";
    }

    private boolean isOnline(AuthCode code, Instant now) {
        Instant heartbeat = code.getLastHeartbeat();
        return heartbeat != null && Duration.between(heartbeat, now).getSeconds() <= ONLINE_SECONDS;
    }

    private UsagePage usagePage(int page, int size) {
        int p = Math.max(0, page);
        int s = Math.max(1, Math.min(50, size));
        Page<ModelUsageStat> pg = modelUsageStatRepository.findByTotalTokensGreaterThan(
                0L,
                PageRequest.of(
                        p,
                        s,
                        Sort.by(Sort.Direction.DESC, "totalTokens")
                                .and(Sort.by(Sort.Direction.DESC, "requestCount"))
                                .and(Sort.by(Sort.Direction.ASC, "providerName"))
                                .and(Sort.by(Sort.Direction.ASC, "modelName"))
                )
        );
        List<Map<String, Object>> rows = new ArrayList<>();
        long sum = 0L;
        for (ModelUsageStat r : pg.getContent()) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("provider", r.getProviderName());
            m.put("model", r.getModelName());
            m.put("tokens", r.getTotalTokens());
            m.put("requests", r.getRequestCount());
            rows.add(m);
            sum += r.getTotalTokens();
        }
        long totalUsed = 0L;
        for (AuthCode c : authCodeRepository.findAll()) {
            totalUsed += Math.max(0L, c.getLifetimeUsedTokens());
        }
        return new UsagePage(rows, totalUsed, pg.getNumber(), pg.getSize(), pg.getTotalPages());
    }

    private record UsagePage(List<Map<String, Object>> rows, long totalTokens, int page, int size, int totalPages) {}
}
