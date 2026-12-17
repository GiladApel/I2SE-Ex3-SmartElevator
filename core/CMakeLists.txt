# Shared C++ core (ADR-0003): static core library + shared library with a C ABI for Python
# (ctypes) + native NDJSON host + doctest suite. The ESP32 build uses library.json instead.
include(FetchContent)

option(ELEVCORE_TESTS "Build the doctest suite" ON)
option(ELEVCORE_SANITIZE "Build with ASan + UBSan (GCC/Clang)" OFF)
option(ELEVCORE_COVERAGE "Build with gcov instrumentation (GCC)" OFF)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Same pinned ArduinoJson as firmware/platformio.ini.
FetchContent_Declare(ArduinoJson
  URL https://github.com/bblanchon/ArduinoJson/archive/refs/tags/v7.4.3.tar.gz
  DOWNLOAD_EXTRACT_TIMESTAMP TRUE SYSTEM)
FetchContent_MakeAvailable(ArduinoJson)

# Bake the source hash in; reconfigure whenever a core source changes. Mutation builds
# (tests/mutation/core.py) pass a fixed hash instead, so a mutant recompiles only its own file.
if(DEFINED ELEVCORE_CORE_HASH_OVERRIDE)
  set(ELEVCORE_CORE_HASH ${ELEVCORE_CORE_HASH_OVERRIDE})
else()
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  file(GLOB_RECURSE ELEVCORE_HASHED CONFIGURE_DEPENDS
    ${CMAKE_CURRENT_SOURCE_DIR}/include/*.hpp ${CMAKE_CURRENT_SOURCE_DIR}/src/*.cpp)
  execute_process(
    COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tools/core_hash.py ${CMAKE_CURRENT_SOURCE_DIR}
    OUTPUT_VARIABLE ELEVCORE_CORE_HASH COMMAND_ERROR_IS_FATAL ANY)
  # Content changes (not only added/removed files) must refresh the baked hash.
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${ELEVCORE_HASHED} tools/core_hash.py)
endif()

if(MSVC)
  set(ELEVCORE_WARNINGS /W4 /WX /permissive- /utf-8)
else()
  set(ELEVCORE_WARNINGS -Wall -Wextra -Wpedantic -Werror -Wconversion -Wsign-conversion
                        -Wdouble-promotion -Wshadow)
endif()

set(ELEVCORE_DEFS ARDUINOJSON_USE_LONG_LONG=1 ARDUINOJSON_ENABLE_STD_STRING=1)

function(elevcore_flags target)
  target_compile_options(${target} PRIVATE ${ELEVCORE_WARNINGS})
  target_compile_definitions(${target} PUBLIC ${ELEVCORE_DEFS})
  if(ELEVCORE_SANITIZE AND NOT MSVC)
    target_compile_options(${target} PUBLIC -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
    target_link_options(${target} PUBLIC -fsanitize=address,undefined)
    if(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
      # One shared ASan runtime for the .so loaded by Python and the host executable.
      execute_process(COMMAND ${CMAKE_CXX_COMPILER} -print-file-name=libclang_rt.asan-x86_64.so
        OUTPUT_VARIABLE asan_rt OUTPUT_STRIP_TRAILING_WHITESPACE)
      get_filename_component(asan_rt_dir "${asan_rt}" DIRECTORY)
      target_link_options(${target} PUBLIC -shared-libasan "-Wl,-rpath,${asan_rt_dir}")
    endif()
  endif()
  if(ELEVCORE_COVERAGE AND NOT MSVC)
    target_compile_options(${target} PUBLIC --coverage -O0)
    target_link_options(${target} PUBLIC --coverage)
  endif()
endfunction()

add_library(elevcore_core STATIC
  src/model.cpp src/route.cpp src/strategies.cpp src/protocol.cpp src/ndjson.cpp src/codec.cpp)
target_include_directories(elevcore_core PUBLIC include)
target_link_libraries(elevcore_core PUBLIC ArduinoJson)
target_compile_definitions(elevcore_core PRIVATE ELEVCORE_CORE_HASH="${ELEVCORE_CORE_HASH}")
elevcore_flags(elevcore_core)

# Browser build (live simulation, ADR-0018): the same core and C ABI as a standalone module with
# no Emscripten JS glue; gui/core.js loads it. scripts/wasm.sh runs this in the pinned emsdk image.
if(EMSCRIPTEN)
  add_executable(elevcore_wasm capi/elevcore_c.cpp)
  target_include_directories(elevcore_wasm PRIVATE capi)
  target_link_libraries(elevcore_wasm PRIVATE elevcore_core)
  set_target_properties(elevcore_wasm PROPERTIES OUTPUT_NAME "elevcore" SUFFIX ".wasm"
    RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/core)
  set(ELEVCORE_EXPORTS _elevcore_abi_version _elevcore_core_hash _elevcore_session_new
    _elevcore_session_free _elevcore_handle _elevcore_car_new _elevcore_car_free
    _elevcore_car_plan _malloc _free)
  list(JOIN ELEVCORE_EXPORTS "," ELEVCORE_EXPORTS)
  target_link_options(elevcore_wasm PRIVATE -sSTANDALONE_WASM --no-entry -sFILESYSTEM=0
    -sALLOW_MEMORY_GROWTH=1 "-sEXPORTED_FUNCTIONS=${ELEVCORE_EXPORTS}")
  elevcore_flags(elevcore_wasm)
  return()
endif()

# Shared library for Python: build/core/elevcore.dll | libelevcore.so
add_library(elevcore SHARED capi/elevcore_c.cpp)
target_include_directories(elevcore PUBLIC capi)
target_link_libraries(elevcore PRIVATE elevcore_core)
set_target_properties(elevcore PROPERTIES PREFIX "" OUTPUT_NAME "elevcore"
  RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/core LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/core)
if(NOT WIN32)
  set_target_properties(elevcore PROPERTIES PREFIX "lib")
endif()
if(MINGW)
  # Self-contained DLL: no libc++/libunwind DLLs to find at ctypes load time.
  target_link_options(elevcore PRIVATE -static)
endif()
elevcore_flags(elevcore)

add_executable(elevcore_host host/main.cpp)
target_link_libraries(elevcore_host PRIVATE elevcore_core)
set_target_properties(elevcore_host PROPERTIES RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/core)
if(MINGW)
  target_link_options(elevcore_host PRIVATE -static)
endif()
elevcore_flags(elevcore_host)

if(ELEVCORE_TESTS)
  FetchContent_Declare(doctest
    URL https://github.com/doctest/doctest/archive/refs/tags/v2.5.3.tar.gz
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE SYSTEM)
  FetchContent_MakeAvailable(doctest)
  enable_testing()
  add_executable(elevcore_tests
    tests/test_main.cpp tests/test_model.cpp tests/test_strategies.cpp tests/test_protocol.cpp
    tests/test_ndjson.cpp tests/test_route.cpp
    capi/elevcore_c.cpp)
  target_include_directories(elevcore_tests PRIVATE capi)
  target_link_libraries(elevcore_tests PRIVATE elevcore_core doctest::doctest)
  if(MINGW)
    target_link_options(elevcore_tests PRIVATE -static)
  endif()
  elevcore_flags(elevcore_tests)
  add_test(NAME elevcore_tests COMMAND elevcore_tests)
endif()
