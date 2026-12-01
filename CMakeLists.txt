cmake_minimum_required(VERSION 3.21)
project(pdf_enhancer_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTOUIC ON)
set(CMAKE_AUTORCC ON)

if(MSVC AND MSVC_VERSION GREATER_EQUAL 1940 AND NOT DEFINED OpenCV_RUNTIME)
    # OpenCV 4.12 prebuilt package ships vc16 binaries; newer MSVC is ABI-compatible.
    set(OpenCV_RUNTIME vc16 CACHE STRING "Force OpenCV runtime for prebuilt package" FORCE)
endif()

find_package(Qt6 REQUIRED COMPONENTS Core Gui Widgets Pdf Concurrent)
find_package(OpenCV REQUIRED)

# The pipeline without a user interface: shared by the app and the tests.
add_library(pdf_enhancer_engine STATIC
    src/PageShape.h
    src/DocumentProcessor.h
    src/DocumentProcessor.cpp
)
target_include_directories(pdf_enhancer_engine PUBLIC ${OpenCV_INCLUDE_DIRS})
target_link_libraries(pdf_enhancer_engine PUBLIC Qt6::Core Qt6::Gui Qt6::Pdf ${OpenCV_LIBS})

# WIN32 hides the console/terminal window on Windows
add_executable(pdf_enhancer_cpp WIN32
    src/main.cpp
    src/MainWindow.h
    src/MainWindow.cpp
)

# Embed Windows app icon into the .exe
if(WIN32)
    set(APP_ICON_RESOURCE "${CMAKE_CURRENT_BINARY_DIR}/app_icon.rc")
    file(WRITE "${APP_ICON_RESOURCE}" "IDI_ICON1 ICON DISCARDABLE \"${CMAKE_CURRENT_SOURCE_DIR}/scanner.ico\"\n")
    target_sources(pdf_enhancer_cpp PRIVATE "${APP_ICON_RESOURCE}")
endif()

target_link_libraries(pdf_enhancer_cpp PRIVATE
    pdf_enhancer_engine
    Qt6::Widgets
    Qt6::Concurrent
)

include(CTest)
if(BUILD_TESTING)
    add_executable(page_shape_test tests/page_shape_test.cpp)
    add_test(NAME page_shape COMMAND page_shape_test)
    add_executable(engine_test tests/engine_test.cpp)
    target_link_libraries(engine_test PRIVATE pdf_enhancer_engine)
    add_test(NAME engine COMMAND engine_test)
endif()
