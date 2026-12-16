cmake_minimum_required(VERSION 3.28.0...3.28.0 FATAL_ERROR)
project(MedAnnotator)

set(EXTENSION_HOMEPAGE "https://github.com/huohuayuzhong/SlicerMedAnnotator")
set(EXTENSION_CATEGORY "Segmentation")
set(EXTENSION_DESCRIPTION "Label CT, MR and radiograph images with boxes, masks, landmarks and connected points. Use a bilingual workbench to check required fields and export each task with its template.")
set(EXTENSION_CONTRIBUTORS "MedAnnotator contributors")
set(EXTENSION_ICONURL "https://raw.githubusercontent.com/huohuayuzhong/SlicerMedAnnotator/main/MedAnnotator/Resources/Icons/MedAnnotator.png")
set(EXTENSION_SCREENSHOTURLS "https://raw.githubusercontent.com/huohuayuzhong/SlicerMedAnnotator/main/MedAnnotator/Resources/Help/en/box.png https://raw.githubusercontent.com/huohuayuzhong/SlicerMedAnnotator/main/MedAnnotator/Resources/Help/en/mask.png https://raw.githubusercontent.com/huohuayuzhong/SlicerMedAnnotator/main/MedAnnotator/Resources/Help/zh/points.png")
set(EXTENSION_DEPENDS "NA")

find_package(Slicer REQUIRED)
include(${Slicer_USE_FILE})
add_subdirectory(MedAnnotator)
install(FILES "${CMAKE_CURRENT_SOURCE_DIR}/LICENSE.txt"
  DESTINATION "${Slicer_INSTALL_QTSCRIPTEDMODULES_LIB_DIR}/Resources/MedAnnotator"
  COMPONENT RuntimeLibraries)
include(${Slicer_EXTENSION_GENERATE_CONFIG})
include(${Slicer_EXTENSION_CPACK})
