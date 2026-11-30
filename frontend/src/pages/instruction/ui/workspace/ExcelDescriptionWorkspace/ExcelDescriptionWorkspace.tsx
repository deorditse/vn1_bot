import {Alert, Button, Progress, Radio, Select, Typography, Upload} from 'antd';
import type {UploadProps} from 'antd';
import {Download, FileSpreadsheet, RotateCcw, Square, UploadCloud} from 'lucide-react';
import {useMemo} from 'react';

import {Card, HStack, VStack} from '@shared/ui';
import type {
  AiDescriptionProductType,
  DescriptionBatchStatus,
  NonMedicineCategory,
} from '../../../api/types';
import type {InstructionInputMode} from '../../../model/types';
import {InstructionSourceSwitch} from '../InstructionSourceSwitch/InstructionSourceSwitch';
import styles from './ExcelDescriptionWorkspace.module.less';

const {Text} = Typography;

const categoryOptions: Array<{label: string; value: NonMedicineCategory}> = [
  {label: 'БАД', value: 'dietary_supplement'},
  {label: 'Лечебное питание', value: 'medical_nutrition'},
  {label: 'Медизделия', value: 'medical_device'},
  {label: 'Средства гигиены', value: 'hygiene'},
  {label: 'Косметика', value: 'cosmetics'},
];

function formatFileSize(size: number) {
  return `${(size / 1024 / 1024).toFixed(2)} МБ`;
}

function isActive(batch: DescriptionBatchStatus | null) {
  return batch ? ['queued', 'running', 'stopping'].includes(batch.status) : false;
}

type ExcelDescriptionWorkspaceProps = {
  batch: DescriptionBatchStatus | null;
  error: string | null;
  file: File | null;
  isDownloading: boolean;
  isStarting: boolean;
  isStopping: boolean;
  nonMedicineCategory: NonMedicineCategory;
  productType: AiDescriptionProductType;
  onDownload: () => void;
  onNewFile: () => void;
  onNonMedicineCategoryChange: (category: NonMedicineCategory) => void;
  onProductTypeChange: (productType: AiDescriptionProductType) => void;
  onRetry: () => void;
  onSelectFile: (file: File) => void;
  onSelectInputMode: (mode: InstructionInputMode) => void;
  onStart: () => void;
  onStop: () => void;
};

export function ExcelDescriptionWorkspace({
  batch,
  error,
  file,
  isDownloading,
  isStarting,
  isStopping,
  nonMedicineCategory,
  productType,
  onDownload,
  onNewFile,
  onNonMedicineCategoryChange,
  onProductTypeChange,
  onRetry,
  onSelectFile,
  onSelectInputMode,
  onStart,
  onStop,
}: ExcelDescriptionWorkspaceProps) {
  const active = isActive(batch);
  const terminal = batch?.status === 'completed' || batch?.status === 'stopped';
  const progress = batch?.total ? Math.round((batch.processed / batch.total) * 100) : 0;
  const uploadProps = useMemo<UploadProps>(() => ({
    accept: '.xls,.xlsx,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    beforeUpload: (nextFile) => {
      if (active || isStarting) {
        return Upload.LIST_IGNORE;
      }
      onSelectFile(nextFile);
      return false;
    },
    maxCount: 1,
    showUploadList: false,
  }), [active, isStarting, onSelectFile]);

  return (
    <Card className={styles.workspace} padding="24">
      <VStack gap="22" max>
        <HStack align="center" gap="14">
          <HStack align="center" className={styles.iconBox} justify="center">
            <FileSpreadsheet size={22}/>
          </HStack>
          <div className={styles.sectionHeading}>
            <Text strong>Пакетная генерация описаний</Text>
            <Text>Загрузите таблицу товаров и скачайте готовый Excel после обработки.</Text>
          </div>
        </HStack>

        <InstructionSourceSwitch disabled={active || isStarting} mode="excel" onChange={onSelectInputMode}/>

        <Upload.Dragger className={styles.dropzone} disabled={active || isStarting} {...uploadProps}>
          <HStack align="center" className={styles.dropContent} gap="14" justify="center">
            <HStack align="center" className={styles.uploadIcon} justify="center">
              <UploadCloud size={24}/>
            </HStack>
            <VStack className={styles.uploadText} gap="4">
              <strong>{file ? file.name : 'Загрузите таблицу товаров'}</strong>
              <span>
                {file
                  ? `Выбран Excel-файл, ${formatFileSize(file.size)}. Нажмите, чтобы заменить.`
                  : 'XLS или XLSX, до 10 МБ и до 1000 строк. Без строки с заголовками.'}
              </span>
            </VStack>
          </HStack>
        </Upload.Dragger>

        <VStack className={styles.formatExample} gap="10" max>
          <div className={styles.sectionHeading}>
            <Text strong>Формат исходной таблицы</Text>
            <Text>Порядок трех столбцов фиксирован. Значение рецепта — только «Да» или «Нет».</Text>
          </div>
          <div className={styles.tableScroll}>
            <table className={styles.exampleTable}>
              <thead>
                <tr>
                  <th>1 · id</th>
                  <th>2 · разметка</th>
                  <th>3 · нужен рецепт</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>31169</td>
                  <td>a:2:{'{'}s:11:&quot;instruction&quot;;…{'}'}</td>
                  <td>Нет</td>
                </tr>
              </tbody>
            </table>
          </div>
        </VStack>

        <VStack gap="10" max>
          <div className={styles.sectionHeading}>
            <Text strong>Тип товаров в файле</Text>
            <Text>Настройка применяется ко всем строкам таблицы.</Text>
          </div>
          <Radio.Group
            disabled={active || isStarting || terminal}
            onChange={(event) => onProductTypeChange(event.target.value as AiDescriptionProductType)}
            optionType="button"
            options={[
              {label: 'Лекарственные препараты', value: 'medicine'},
              {label: 'Нелекарственные товары', value: 'non_medicine'},
            ]}
            value={productType}
          />
          {productType === 'non_medicine' && (
            <Select
              aria-label="Категория нелекарственного товара"
              disabled={active || isStarting || terminal}
              onChange={onNonMedicineCategoryChange}
              options={categoryOptions}
              value={nonMedicineCategory}
            />
          )}
        </VStack>

        {batch && (
          <VStack className={styles.progressPanel} gap="12" max>
            <Progress
              percent={progress}
              status={batch.status === 'failed' ? 'exception' : terminal ? 'success' : 'active'}
            />
            <HStack justify="between" max wrap="wrap">
              <Text strong>{`Обработано ${batch.processed} из ${batch.total}`}</Text>
              <HStack gap="16">
                <Text type="success">Успешно {batch.success}</Text>
                <Text type={batch.errors ? 'danger' : 'secondary'}>Ошибок {batch.errors}</Text>
              </HStack>
            </HStack>
            {batch.status === 'stopping' && <Text type="secondary">Останавливаем новые задачи…</Text>}
          </VStack>
        )}

        {batch?.status === 'completed' && (
          <Alert message="Файл готов к скачиванию" showIcon type="success"/>
        )}
        {batch?.status === 'stopped' && (
          <Alert
            message="Генерация остановлена"
            description="Результат содержит только завершенные строки. Не начатые строки в файл не добавлены."
            showIcon
            type="warning"
          />
        )}
        {error && <Alert message={error} showIcon type="error"/>}

        <HStack className={styles.actions} gap="10" justify="end" max wrap="wrap">
          {active ? (
            <Button
              danger
              disabled={batch?.status === 'stopping' || isStopping}
              icon={<Square size={16}/>} loading={isStopping}
              onClick={onStop}
              size="large"
            >
              Остановить
            </Button>
          ) : terminal ? (
            <>
              <Button icon={<RotateCcw size={16}/>} onClick={onNewFile} size="large">
                Выбрать новый файл
              </Button>
              <Button
                icon={<Download size={17}/>} loading={isDownloading}
                onClick={onDownload}
                size="large"
                type="primary"
              >
                Скачать Excel
              </Button>
            </>
          ) : batch?.status === 'failed' ? (
            <>
              <Button icon={<UploadCloud size={16}/>} onClick={onNewFile} size="large">Выбрать новый файл</Button>
              <Button disabled={!file} icon={<RotateCcw size={16}/>} onClick={onRetry} size="large" type="primary">
                Повторить
              </Button>
            </>
          ) : (
            <Button
              disabled={!file}
              icon={<FileSpreadsheet size={17}/>} loading={isStarting}
              onClick={onStart}
              size="large"
              type="primary"
            >
              Начать генерацию
            </Button>
          )}
        </HStack>
      </VStack>
    </Card>
  );
}
