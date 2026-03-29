package com.aiops.admin.web;

import com.aiops.admin.dto.AssetClientRequest;
import com.aiops.admin.dto.AssetUpsertRequest;
import com.aiops.admin.dto.ServerAssetDto;
import com.aiops.admin.service.ServerAssetService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 局域网服务器资产 CRUD（无密码字段）。客户端凭 licenseId + MAC 同步清单。
 */
@RestController
@RequestMapping("/api/assets")
@RequiredArgsConstructor
public class ServerAssetApiController {

    private final ServerAssetService serverAssetService;

    @PostMapping("/list")
    public ResponseEntity<?> list(@Valid @RequestBody AssetClientRequest req) {
        try {
            List<ServerAssetDto> list = serverAssetService.list(req.getLicenseId(), req.getMac());
            return ResponseEntity.ok(Map.of("ok", true, "assets", list));
        } catch (IllegalStateException e) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body(Map.of("ok", false, "message", e.getMessage()));
        }
    }

    @PostMapping
    public ResponseEntity<?> create(@Valid @RequestBody AssetUpsertRequest req) {
        try {
            ServerAssetDto dto = serverAssetService.create(
                    req.getLicenseId(),
                    req.getMac(),
                    req.getAlias(),
                    req.getIp(),
                    req.getPort(),
                    req.getUsername()
            );
            return ResponseEntity.ok(Map.of("ok", true, "asset", dto));
        } catch (IllegalStateException e) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body(Map.of("ok", false, "message", e.getMessage()));
        }
    }

    @PutMapping("/{id}")
    public ResponseEntity<?> update(@PathVariable Long id, @Valid @RequestBody AssetUpsertRequest req) {
        try {
            ServerAssetDto dto = serverAssetService.update(
                    id,
                    req.getLicenseId(),
                    req.getMac(),
                    req.getAlias(),
                    req.getIp(),
                    req.getPort(),
                    req.getUsername()
            );
            return ResponseEntity.ok(Map.of("ok", true, "asset", dto));
        } catch (IllegalStateException e) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body(Map.of("ok", false, "message", e.getMessage()));
        } catch (IllegalArgumentException e) {
            return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("ok", false, "message", e.getMessage()));
        }
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<?> delete(
            @PathVariable Long id,
            @RequestParam String licenseId,
            @RequestParam String mac
    ) {
        try {
            serverAssetService.delete(id, licenseId, mac);
            return ResponseEntity.ok(Map.of("ok", true));
        } catch (IllegalStateException e) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body(Map.of("ok", false, "message", e.getMessage()));
        } catch (IllegalArgumentException e) {
            return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("ok", false, "message", e.getMessage()));
        }
    }
}
