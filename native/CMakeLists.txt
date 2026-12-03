# P0 spike (RUNTIME-001 / ADR-047): minimal native Qt 6 host for the
# existing QML shell with stub bridges. Not the product build; it exists to
# measure startup/RSS and to enumerate the QML bridge surface the P4 port
# must implement (native/spike-qml-issues.txt).
cmake_minimum_required(VERSION 3.24)
project(perflens-spike LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 REQUIRED COMPONENTS Core Gui Qml Quick)

qt_add_executable(perflens-spike
    main.cpp
    stubs_generated.h
)

target_include_directories(perflens-spike PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(perflens-spike PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Qml
    Qt6::Quick
)
