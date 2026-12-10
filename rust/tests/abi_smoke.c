/* Native C consumer of the exact compiled Windows DLL. No LabVIEW required. */
#include <windows.h>
#include <stdio.h>
#include <math.h>
#include <string.h>
#include "vibration_engine.h"
#include "vibration_multi.h"
#include "vibration_sine.h"
#include "vibration_shock.h"
#include "vibration_octave.h"
#include "vibration_filters.h"
#include "vibration_math.h"
#include "vibration_display.h"
#include "vibration_network.h"
#include "vibration_simulator.h"
_Static_assert(sizeof(void*)==8,"Windows x64 only");
_Static_assert(sizeof(VeInfo)==56,"VeInfo");
_Static_assert(sizeof(VeStatistics)==40,"VeStatistics");
_Static_assert(sizeof(VeMultiInfo)==80,"VeMultiInfo");
_Static_assert(offsetof(VeMultiInfo,segments)==56,"VeMultiInfo segments");
_Static_assert(sizeof(VeCrossBin)==80,"VeCrossBin");
_Static_assert(sizeof(VeSineInfo)==72,"VeSineInfo");
_Static_assert(sizeof(VeSineRow)==48,"VeSineRow");
_Static_assert(sizeof(VeShockInfo)==48,"VeShockInfo");
_Static_assert(sizeof(VeShockBin)==72,"VeShockBin");
_Static_assert(sizeof(VeBand)==24,"VeBand");
_Static_assert(sizeof(VeBandValue)==40,"VeBandValue");
_Static_assert(sizeof(VeSos)==40,"VeSos");
_Static_assert(sizeof(VeFilterInfo)==32,"VeFilterInfo");
_Static_assert(sizeof(VeMathInfo)==32,"VeMathInfo");
_Static_assert(sizeof(VeMathPair)==16,"VeMathPair");
_Static_assert(sizeof(VeEnvelopeBin)==72,"VeEnvelopeBin");
_Static_assert(sizeof(VePeak)==40,"VePeak");
_Static_assert(sizeof(VeWaterfallMeta)==32,"VeWaterfallMeta");
_Static_assert(sizeof(VeWaterfallInfo)==32,"VeWaterfallInfo");
_Static_assert(sizeof(VeSimChannel)==48,"VeSimChannel");
_Static_assert(sizeof(VeSimBlock)==64,"VeSimBlock");
typedef uint32_t (__cdecl *Version)(void);
typedef MultiEngine* (__cdecl *Create)(uint32_t,double,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t);
typedef int32_t (__cdecl *Submit)(const MultiEngine*,uint64_t,uint32_t,const float*,size_t);
typedef int32_t (__cdecl *Read)(const MultiEngine*,VeMultiInfo*,VeStatistics*,size_t,double*,double*,size_t);
typedef void (__cdecl *Destroy)(MultiEngine*);
#define LOAD(var,type,name) type var=NULL; do { FARPROC q=GetProcAddress(dll,name); if(!q){fprintf(stderr,"Missing %s\n",name);return 2;} memcpy(&var,&q,sizeof(var)); } while(0)
int wmain(int argc,wchar_t **argv){
 if(argc!=2)return 1;
 HMODULE dll=LoadLibraryW(argv[1]);
 if(!dll){fprintf(stderr,"LoadLibraryW failed %lu\n",GetLastError());return 2;}
 LOAD(version,Version,"ve_abi_version");
 LOAD(create,Create,"ve_multi_create");
 LOAD(submit,Submit,"ve_multi_submit");
 LOAD(read,Read,"ve_multi_read");
 LOAD(destroy,Destroy,"ve_multi_destroy");
 if(version()!=1)return 3;
 MultiEngine *h=create(2,102400.,1024,1024,1024,4,0,1,0);
 if(!h)return 4;
 float x[2048];for(size_t i=0;i<2048;i++)x[i]=(i<1024)?1.f:2.f;
 VeMultiInfo info={0};VeStatistics stats[2]={0};double a[1026]={0},p[1026]={0};
 int32_t rc=submit(h,0,1024,x,2048);
 if(rc!=VE_OK){destroy(h);return 5;}
 ULONGLONG deadline=GetTickCount64()+5000;
 do{rc=read(h,&info,stats,2,a,p,1026);if(rc==VE_OK&&info.stream.processed_blocks==1)break;Sleep(1);}while(GetTickCount64()<deadline);
 int good=rc==VE_OK&&info.stream.processed_blocks==1&&info.stream.next_sample==1024&&info.stream.spectrum_valid&&
     fabs(a[0]-1.)<1e-9&&fabs(a[513]-2.)<1e-9&&fabs(stats[1].rms-2.)<1e-9;
 destroy(h);FreeLibrary(dll);
 if(!good)return 6;
 puts("Native Windows C ABI smoke: layout assertions and DLL calls passed");
 return 0;
}
