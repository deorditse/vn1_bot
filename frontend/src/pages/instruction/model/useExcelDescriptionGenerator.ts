import {useCallback, useEffect, useRef, useState} from 'react';

import type {
  AiDescriptionProductType,
  DescriptionBatchStatus,
  NonMedicineCategory,
} from '../api/types';
import {
  useCancelDescriptionBatchMutation,
  useDownloadDescriptionBatchResultMutation,
  useLazyGetDescriptionBatchStatusQuery,
  useStartDescriptionBatchMutation,
} from '../api/instructionApi';

const MAX_EXCEL_FILE_SIZE = 10 * 1024 * 1024;
const TERMINAL_STATUSES = new Set<DescriptionBatchStatus['status']>(['completed', 'stopped', 'failed']);

function getBatchErrorMessage(error: unknown, fallback: string) {
  if (typeof error === 'object' && error !== null) {
    if ('data' in error && typeof error.data === 'object' && error.data !== null && 'detail' in error.data) {
      const detail = error.data.detail;
      if (typeof detail === 'string') {
        return detail;
      }
    }
    if ('error' in error && typeof error.error === 'string') {
      return error.error;
    }
  }
  return error instanceof Error ? error.message : fallback;
}

export function validateExcelFile(file: File): string | null {
  if (!/\.(xls|xlsx)$/i.test(file.name)) {
    return 'Выберите файл XLS или XLSX';
  }
  if (file.size > MAX_EXCEL_FILE_SIZE) {
    return 'Размер Excel-файла не должен превышать 10 МБ';
  }
  return null;
}

type UseExcelDescriptionGeneratorOptions = {
  pollIntervalMs?: number;
};

export function useExcelDescriptionGenerator({pollIntervalMs = 1000}: UseExcelDescriptionGeneratorOptions = {}) {
  const [file, setFile] = useState<File | null>(null);
  const [productType, setProductType] = useState<AiDescriptionProductType>('medicine');
  const [nonMedicineCategory, setNonMedicineCategory] = useState<NonMedicineCategory>('dietary_supplement');
  const [batch, setBatch] = useState<DescriptionBatchStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [startBatch, {isLoading: isStarting}] = useStartDescriptionBatchMutation();
  const [getBatchStatus] = useLazyGetDescriptionBatchStatusQuery();
  const [cancelBatch, {isLoading: isStopping}] = useCancelDescriptionBatchMutation();
  const [downloadBatchResult, {isLoading: isDownloading}] = useDownloadDescriptionBatchResultMutation();
  const timerRef = useRef<number | null>(null);
  const requestVersionRef = useRef(0);

  const clearPolling = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const poll = useCallback(async (jobId: string, version: number) => {
    try {
      const nextBatch = await getBatchStatus({jobId}).unwrap();
      if (requestVersionRef.current !== version) {
        return;
      }
      setBatch(nextBatch);
      if (nextBatch.status === 'failed') {
        setError(nextBatch.failure_reason || 'Пакетная генерация завершилась с ошибкой');
      } else {
        setError(null);
      }
      if (!TERMINAL_STATUSES.has(nextBatch.status)) {
        timerRef.current = window.setTimeout(() => void poll(jobId, version), pollIntervalMs);
      }
    } catch (pollError) {
      if (requestVersionRef.current === version) {
        setError(getBatchErrorMessage(pollError, 'Не удалось получить статус генерации'));
        timerRef.current = window.setTimeout(() => void poll(jobId, version), pollIntervalMs);
      }
    }
  }, [getBatchStatus, pollIntervalMs]);

  const schedulePolling = useCallback((jobId: string, version: number) => {
    clearPolling();
    timerRef.current = window.setTimeout(() => void poll(jobId, version), pollIntervalMs);
  }, [clearPolling, poll, pollIntervalMs]);

  useEffect(() => () => {
    requestVersionRef.current += 1;
    clearPolling();
  }, [clearPolling]);

  const selectFile = useCallback((nextFile: File) => {
    const validationError = validateExcelFile(nextFile);
    if (validationError) {
      setFile(null);
      setError(validationError);
      return;
    }
    requestVersionRef.current += 1;
    clearPolling();
    setFile(nextFile);
    setBatch(null);
    setError(null);
  }, [clearPolling]);

  const reset = useCallback(() => {
    requestVersionRef.current += 1;
    clearPolling();
    setFile(null);
    setBatch(null);
    setError(null);
  }, [clearPolling]);

  const start = useCallback(async () => {
    if (!file) {
      setError('Выберите файл XLS или XLSX');
      return;
    }
    const validationError = validateExcelFile(file);
    if (validationError) {
      setError(validationError);
      return;
    }

    const version = requestVersionRef.current + 1;
    requestVersionRef.current = version;
    clearPolling();
    setBatch(null);
    setError(null);

    try {
      const nextBatch = await startBatch({
        file,
        productType,
        nonMedicineCategory: productType === 'non_medicine' ? nonMedicineCategory : undefined,
      }).unwrap();
      if (requestVersionRef.current !== version) {
        return;
      }
      setBatch(nextBatch);
      if (!TERMINAL_STATUSES.has(nextBatch.status)) {
        schedulePolling(nextBatch.job_id, version);
      }
    } catch (startError) {
      if (requestVersionRef.current === version) {
        setError(getBatchErrorMessage(startError, 'Не удалось запустить пакетную генерацию'));
      }
    }
  }, [clearPolling, file, nonMedicineCategory, productType, schedulePolling, startBatch]);

  const stop = useCallback(async () => {
    if (!batch || TERMINAL_STATUSES.has(batch.status)) {
      return;
    }
    setError(null);
    try {
      const nextBatch = await cancelBatch({jobId: batch.job_id}).unwrap();
      setBatch(nextBatch);
      const version = requestVersionRef.current;
      if (TERMINAL_STATUSES.has(nextBatch.status)) {
        clearPolling();
      } else {
        schedulePolling(nextBatch.job_id, version);
      }
    } catch (stopError) {
      setError(getBatchErrorMessage(stopError, 'Не удалось остановить генерацию'));
    }
  }, [batch, cancelBatch, clearPolling, schedulePolling]);

  const download = useCallback(async () => {
    if (!batch?.can_download || !file) {
      return;
    }
    setError(null);
    try {
      const blob = await downloadBatchResult({jobId: batch.job_id}).unwrap();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const sourceStem = file.name.replace(/\.(xls|xlsx)$/i, '') || 'result';
      link.href = url;
      link.download = `ai_descriptions_${sourceStem}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(getBatchErrorMessage(downloadError, 'Не удалось скачать результат'));
    }
  }, [batch, downloadBatchResult, file]);

  return {
    batch,
    error,
    file,
    isDownloading,
    isStarting,
    isStopping,
    nonMedicineCategory,
    productType,
    download,
    reset,
    selectFile,
    setNonMedicineCategory,
    setProductType,
    start,
    stop,
  };
}
