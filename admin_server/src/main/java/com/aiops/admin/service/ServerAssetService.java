package com.aiops.admin.service;

import com.aiops.admin.dto.AssetSyncItem;
import com.aiops.admin.dto.ServerAssetDto;
import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.entity.ServerAsset;
import com.aiops.admin.repo.AuthCodeRepository;
import com.aiops.admin.repo.ServerAssetRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
@RequiredArgsConstructor
public class ServerAssetService {

    private final AuthCodeRepository authCodeRepository;
    private final ServerAssetRepository serverAssetRepository;
    private final AuthCodeService authCodeService;

    private AuthCode resolveAuth(String licenseId, String mac) {
        authCodeService.requireUsable(licenseId, mac);
        return authCodeRepository.findByCode(licenseId.trim())
                .orElseThrow(() -> new IllegalStateException("INVALID_LICENSE"));
    }

    @Transactional(readOnly = true)
    public List<ServerAssetDto> list(String licenseId, String mac) {
        AuthCode ac = resolveAuth(licenseId, mac);
        return serverAssetRepository.findByAuthCode_IdOrderByIdAsc(ac.getId()).stream()
                .map(this::toDto)
                .toList();
    }

    @Transactional
    public ServerAssetDto create(String licenseId, String mac, String alias, String ip, int port, String username) {
        AuthCode ac = resolveAuth(licenseId, mac);
        ServerAsset a = ServerAsset.builder()
                .authCode(ac)
                .alias(alias.trim())
                .ip(ip.trim())
                .port(port)
                .username(username.trim())
                .build();
        serverAssetRepository.save(a);
        return toDto(a);
    }

    @Transactional
    public ServerAssetDto update(
            Long id,
            String licenseId,
            String mac,
            String alias,
            String ip,
            int port,
            String username
    ) {
        AuthCode ac = resolveAuth(licenseId, mac);
        ServerAsset a = serverAssetRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("NOT_FOUND"));
        if (!a.getAuthCode().getId().equals(ac.getId())) {
            throw new IllegalArgumentException("FORBIDDEN");
        }
        a.setAlias(alias.trim());
        a.setIp(ip.trim());
        a.setPort(port);
        a.setUsername(username.trim());
        serverAssetRepository.save(a);
        return toDto(a);
    }

    @Transactional
    public void delete(Long id, String licenseId, String mac) {
        AuthCode ac = resolveAuth(licenseId, mac);
        if (!serverAssetRepository.existsByIdAndAuthCode_Id(id, ac.getId())) {
            throw new IllegalArgumentException("NOT_FOUND");
        }
        serverAssetRepository.deleteById(id);
    }

    private ServerAssetDto toDto(ServerAsset a) {
        return ServerAssetDto.builder()
                .id(a.getId())
                .alias(a.getAlias())
                .ip(a.getIp())
                .port(a.getPort())
                .username(a.getUsername())
                .build();
    }
}
