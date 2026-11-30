export type UploadInstructionFileRequest = {
  file: File;
};

export type UploadInstructionFileResponse = {
  file_id: string;
  file_name: string;
};

export type GenerateInstructionRequest = {
  fileId: string;
};

export type GenerateInstructionResponse = {
  html_menu: string;
  html_content: string;
};

export type AiDescriptionProductType = 'medicine' | 'non_medicine';

export type NonMedicineCategory = 'dietary_supplement' | 'medical_nutrition' | 'medical_device' | 'hygiene' | 'cosmetics';

export type GenerateAiDescriptionRequest = {
  fileId?: string;
  instructionText?: string;
  productType: AiDescriptionProductType;
  nonMedicineCategory?: NonMedicineCategory;
};

export type GenerateAiDescriptionResponse = {
  description: string;
};

export type DescriptionBatchJobStatus =
  | 'queued'
  | 'running'
  | 'stopping'
  | 'stopped'
  | 'completed'
  | 'failed';

export type DescriptionBatchStatus = {
  job_id: string;
  status: DescriptionBatchJobStatus;
  total: number;
  processed: number;
  success: number;
  errors: number;
  can_download: boolean;
  failure_reason: string | null;
};

export type StartDescriptionBatchRequest = {
  file: File;
  productType: AiDescriptionProductType;
  nonMedicineCategory?: NonMedicineCategory;
};

export type DescriptionBatchJobRequest = {
  jobId: string;
};
