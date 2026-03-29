package com.aiops.admin.dto;

import jakarta.validation.constraints.NotBlank;
import lombok.Data;

@Data
public class AuthRequest {
    /** License UUID from decoded auth pack (after Base64 decode, segment after '|'). */
    @NotBlank
    private String licenseId;
    @NotBlank
    private String mac;
    @NotBlank
    private String computerName;
    @NotBlank
    private String localIp;
    private String clientVersion;
}
