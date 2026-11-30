import {baseApiSlice} from '@shared/api';
import type {
    DescriptionBatchJobRequest,
    DescriptionBatchStatus,
    GenerateAiDescriptionRequest,
    GenerateAiDescriptionResponse,
    GenerateInstructionRequest,
    GenerateInstructionResponse,
    StartDescriptionBatchRequest,
    UploadInstructionFileRequest,
    UploadInstructionFileResponse,
} from './types';

export const instructionApi = baseApiSlice.injectEndpoints({
    endpoints: (builder) => ({
        uploadInstructionFile: builder.mutation<UploadInstructionFileResponse, UploadInstructionFileRequest>({
            query: ({file}) => {
                const formData = new FormData();
                formData.append('file', file);

                return {
                    url: '/generator/generate/file',
                    method: 'POST',
                    body: formData,
                };
            },
            invalidatesTags: ['INSTRUCTION'],
        }),
        generateInstruction: builder.mutation<GenerateInstructionResponse, GenerateInstructionRequest>({
            query: ({fileId}) => ({
                url: '/generator/generate/instruction',
                method: 'POST',
                body: {
                    file_id: fileId,
                },
            }),
            invalidatesTags: ['INSTRUCTION'],
        }),
        generateAiDescription: builder.mutation<GenerateAiDescriptionResponse, GenerateAiDescriptionRequest>({
            query: ({fileId, instructionText, nonMedicineCategory, productType}) => ({
                url: '/generator/generate/ai_short_description',
                method: 'POST',
                body: {
                    file_id: fileId,
                    instruction_text: instructionText,
                    product_type: productType,
                    non_medicine_category: nonMedicineCategory,
                },
            }),
            invalidatesTags: ['INSTRUCTION'],
        }),
        startDescriptionBatch: builder.mutation<DescriptionBatchStatus, StartDescriptionBatchRequest>({
            query: ({file, nonMedicineCategory, productType}) => {
                const formData = new FormData();
                formData.append('file', file);
                formData.append('product_type', productType);
                if (nonMedicineCategory) {
                    formData.append('non_medicine_category', nonMedicineCategory);
                }

                return {
                    url: '/generator/description-batches',
                    method: 'POST',
                    body: formData,
                };
            },
        }),
        getDescriptionBatchStatus: builder.query<DescriptionBatchStatus, DescriptionBatchJobRequest>({
            query: ({jobId}) => `/generator/description-batches/${jobId}`,
        }),
        cancelDescriptionBatch: builder.mutation<DescriptionBatchStatus, DescriptionBatchJobRequest>({
            query: ({jobId}) => ({
                url: `/generator/description-batches/${jobId}/cancel`,
                method: 'POST',
            }),
        }),
        downloadDescriptionBatchResult: builder.mutation<Blob, DescriptionBatchJobRequest>({
            query: ({jobId}) => ({
                url: `/generator/description-batches/${jobId}/result`,
                method: 'GET',
                responseHandler: (response) => response.blob(),
            }),
        }),
    }),
});

export const {
    useCancelDescriptionBatchMutation,
    useDownloadDescriptionBatchResultMutation,
    useGenerateAiDescriptionMutation,
    useGenerateInstructionMutation,
    useLazyGetDescriptionBatchStatusQuery,
    useStartDescriptionBatchMutation,
    useUploadInstructionFileMutation,
} = instructionApi;
