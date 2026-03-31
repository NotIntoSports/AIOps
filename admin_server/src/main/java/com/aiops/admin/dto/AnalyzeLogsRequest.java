package com.aiops.admin.dto;

import lombok.Data;

import java.util.ArrayList;
import java.util.List;

@Data
public class AnalyzeLogsRequest {
    /** When non-empty, analyze exactly these log row ids (max 40). */
    private List<Long> ids = new ArrayList<>();
    /** When ids empty: same paging as /manage/logs/api */
    private Integer page;
    private Integer size;
    private String license;
    private String level;
    /** Optional focus question from the admin */
    private String question;
}
