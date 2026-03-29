package com.aiops.admin.dto;

import jakarta.validation.constraints.NotBlank;
import lombok.Data;

@Data
public class AssetClientRequest {
    @NotBlank
    private String licenseId;
    @NotBlank
    private String mac;
}
