# Зависимости и происхождение данных

- Android SDK 35: https://developer.android.com/tools/sdkmanager
- Android SDK platform 35 r02: SHA-1 0bb560a90a7a2cbd0dd8348224d518b638fe7949 (репозиторий Google).
- Build Tools 35.0.0: SHA-1 2cfaa0bbb2336e9ec18ed3ecea84fa2e2af607bc (репозиторий Google).
- Tesseract4Android 4.9.0: https://github.com/adaptech-cz/Tesseract4Android ; AAR: https://jitpack.io/cz/adaptech/tesseract4android/tesseract4android/4.9.0/tesseract4android-4.9.0.aar ; SHA-256 bce5d6413a1a5ae3d7240033fbbc851ba3217d0a08d9769400e17a077f42cb2a.
- ECJ 3.40.0: https://repo.maven.apache.org/maven2/org/eclipse/jdt/ecj/3.40.0/ecj-3.40.0.jar ; SHA-256 05cc22a24e7982970f63a405fc6c820bc80b806f27f3c5a6236fc475f8f7152b.
- Tessdata fast 4.1.0 (Apache 2.0): https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0
  - rus.traineddata SHA-256 e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225
  - eng.traineddata SHA-256 7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2

Обе модели сверены с файлом официального релиза. Лицензии Tesseract, Tesseract4Android, Tessdata и связанных нативных библиотек включены в app/src/main/assets/licenses. Они относятся к сторонним компонентам; не являются лицензией исходников FIC. Синтетические изображения fixture созданы для локальных OCR-тестов, не содержат реальных документов пользователей.
