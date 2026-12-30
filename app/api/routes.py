from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi import Request as HttpRequest
from pydantic import BaseModel, Field

from domain.request import Status
from services.requests import RequestService

router = APIRouter(prefix="/v1/requests")


class NewRequest(BaseModel):
    user_input: str = Field(min_length=1, max_length=2000)


class Created(BaseModel):
    id: str


class RequestStatus(BaseModel):
    id: str
    status: Status


def get_service(request: HttpRequest) -> RequestService:
    return request.app.state.service


Service = Annotated[RequestService, Depends(get_service)]


@router.post("", status_code=201, response_model=Created)
async def create(body: NewRequest, service: Service):
    return Created(id=(await service.create(body.user_input)).id)


@router.post("/{request_id}/process", status_code=202, response_model=RequestStatus)
async def process(request_id: str, response: Response, service: Service):
    request = await service.submit(request_id)
    if request.finished:
        response.status_code = 200
    return RequestStatus(id=request.id, status=request.status)


@router.get("/{request_id}", response_model=RequestStatus)
async def read(request_id: str, service: Service):
    request = await service.get(request_id)
    return RequestStatus(id=request.id, status=request.status)
