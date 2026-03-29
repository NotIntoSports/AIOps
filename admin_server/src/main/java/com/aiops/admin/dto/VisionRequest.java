package com.aiops.admin.dto;

import jakarta.validation.constraints.NotBlank;
import lombok.Data;

@Data
public class VisionRequest {
    @NotBlank
    private String licenseId;
    @NotBlank
    private String mac;
    @NotBlank
    private String imageBase64;
    private String prompt;
    private String model;
}
