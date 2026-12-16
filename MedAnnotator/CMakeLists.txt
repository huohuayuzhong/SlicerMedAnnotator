set(MODULE_NAME MedAnnotator)
file(GLOB LIB_SRCS CONFIGURE_DEPENDS RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}" "MedAnnotatorLib/*.py")
file(GLOB TEMPLATES CONFIGURE_DEPENDS RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}" "Resources/Templates/*.json")
set(EXAMPLES Resources/Examples/MR.nrrd)
file(GLOB_RECURSE HELP_FILES CONFIGURE_DEPENDS RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}"
  "Resources/Help/*.html" "Resources/Help/*.png" "Resources/Help/*.css" "Resources/Help/*.js")
foreach(case_name IN ITEMS MR CTBoxes DRBox CT DR DRDraft Axes)
  list(APPEND EXAMPLES "Resources/Examples/${case_name}.medanno.zip")
endforeach()
slicerMacroBuildScriptedModule(
  NAME ${MODULE_NAME}
  SCRIPTS MedAnnotator.py ${LIB_SRCS}
  RESOURCES Resources/Icons/MedAnnotator.svg Resources/Icons/MedAnnotator.png
    ${TEMPLATES} ${EXAMPLES} ${HELP_FILES}
  WITH_GENERIC_TESTS
)
if(BUILD_TESTING)
  slicer_add_python_unittest(SCRIPT MedAnnotator.py)
endif()
